"""Safelight Darkroom. One pending print spans both comparison tools."""

from functools import partial

from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtWidgets import QAbstractButton, QSizePolicy, QStackedLayout, QVBoxLayout, QWidget

from negpy.desktop.view.shortcut_registry import display_key, key_for
from negpy.desktop.view.widgets.elided_label import ElidedLabel
from negpy.kernel.system.i18n import tr
from safelight_app import comparisons, crop
from safelight_app.controls import action_tip
from safelight_app.edits import EditDraft
from safelight_app.live_preview import LivePreview
from safelight_app.live_render import DRAG_EDGE
from safelight_app.previews import PreviewQueue, preview_key
from safelight_app.profiles import Profile
from safelight_app.roll import latest_settings
from safelight_engine import adjust, control_ranges, controls, print_base
from safelight_view import SafelightAlert, paper_button
from .crop_flow import CropFlow
from .enlarger import LightTable
from .profiles import ProfileTable
from .proofs import ProofTable
from .scale import signed
from .widgets import CENTER, INK, button, label, menu, photo, row, rule, show_menu, symbol

PRINT_EDGE = 1600
GRID_EDGE = 1100
SELECT_ROW = ("direct", "detail_grid", "full_frames")
ARROWS = {"prev": (-1, 0), "next": (1, 0), "up": (0, -1), "down": (0, 1)}


class Editor(QWidget):
    def __init__(self, window, proof, position):
        super().__init__(window.page)
        self.host = window
        self.index = window.edit_index
        self.row = window.session.frames[self.index]
        self.bw = window.session.roll["bw"]
        self.proof = self.print = proof
        self.live = LivePreview(self)
        self.settled = None
        self.crop_flow = None
        self.table = None
        self.profiles = None
        self.showing = False
        self.loading = False
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(lambda: self.status.setVisible(self.loading and not self.showing))
        self.setObjectName("darkroom")
        self.setStyleSheet(f"QWidget#darkroom {{background:{INK}}}")
        layout = QVBoxLayout(self)
        layout.setSpacing(0)
        layout.setContentsMargins(0, 0, 0, 0)
        self.make_header()
        layout.addWidget(self.header)
        self.stack = QStackedLayout()
        layout.addLayout(self.stack, 1)
        self.desk = LightTable(self, proof, self.bw, position, control_ranges(self.row))
        self.stack.addWidget(self.desk)
        self.desk.adjustment.connect(self.adjust)
        self.desk.compare.connect(self.start)
        self.desk.crop_requested.connect(self.open_crop)
        self.desk.turn.connect(window.turn)
        self.desk.help_requested.connect(self.help)
        self.status = label(tr("Rendering print…"), "background:#262523;padding:7px 12px;border-radius:5px", self.desk)
        self.status.adjustSize()
        self.status.move(16, 16)
        self.status.hide()
        self.refresh()

    def make_header(self):
        w = self.host
        self.header = QWidget()
        self.header.setFixedHeight(74)
        layout = row(self.header, 26, 10)
        self.back = button("sheet", tr("Contact Sheet"), w.sheet, "back", text=True)
        self.seam = rule()
        title_style = "font:31px Newsreader;padding-top:7px"
        if w.imports.has_status:
            self.title = ElidedLabel(w.session.roll["title"])
            self.title.setTextFormat(Qt.TextFormat.PlainText)
            self.title.setStyleSheet(title_style)
        else:
            self.title = label("", title_style)
        self.title.setIndent(0)
        self.title.setToolTip(w.session.roll["title"])
        layout.addWidget(self.back)
        layout.addWidget(self.seam)
        layout.addWidget(self.title, 1)
        self.history = button("print_history", tr("Compare Prints"), w.history, "clock")
        self.baseline = button("proof", tr("Show Proof"), self.toggle_proof, "proof", check=True, key="loupe")
        self.export = paper_button(tr("Export…"), tr("Save a full-size JPEG."), height=36)
        self.export.clicked.connect(w.jpeg)
        self.more = button("more", tr("More options"), self.options, "more")
        self.standard = (self.history, self.baseline, rule(), self.export, self.more)
        self.compare = button("compare", tr("Compare"), self.toggle_compare, "split", text=True)
        self.cancel = button("cancel", tr("Cancel"), self.discard, text=True, key="escape")
        self.apply = paper_button(tr("Apply"), tr("Save the preview as one print version."), height=36)
        self.apply.setObjectName("apply")
        self.apply.setStyleSheet(self.apply.styleSheet() + "QPushButton:disabled {background:#aba69d;color:#302e2b}")
        self.apply.clicked.connect(self.commit)
        self.updating = label("")
        self.updating.hide()
        layout.addWidget(self.updating)
        self.trial = (self.compare, rule(), self.cancel, self.apply)
        for item in (*self.standard, *self.trial):
            layout.addWidget(item)
            item.setVisible(item in self.standard)
        self.frames = QWidget(self.header)
        frame_row = row(self.frames)
        self.prev = button("prev", tr("Previous frame"), partial(w.step, -1), "back")
        self.next = button("next", tr("Next frame"), partial(w.step, 1), "next")
        self.number = tr("Frame {number}", number=f"{self.index + 1:02}").upper()
        caption = label(self.number, "font:12px Menlo; letter-spacing:1px; color:#bdb7ae")
        caption.setToolTip(self.row["asset"]["name"])
        caption.setAlignment(CENTER)
        frame_row.addWidget(self.prev)
        frame_row.addWidget(caption, 1)
        frame_row.addWidget(self.next)
        self.frames.setFixedSize(170, 42)
        if w.add_import_status(layout):
            self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            layout.insertWidget(3, self.frames)
            layout.insertStretch(4)
        self.prev.setEnabled(len(w.queue) > 1)
        self.next.setEnabled(len(w.queue) > 1)

    def resizeEvent(self, event):
        self.layout_header()

    def layout_header(self):
        if self.header.layout().indexOf(self.frames) >= 0:
            return
        self.frames.move((self.width() - self.frames.width()) // 2, 16)
        self.frames.raise_()
        maximum = self.frames.x() - (30 if self.table or self.profiles or self.crop_flow else 184)
        self.title.setText(
            self.title.fontMetrics().elidedText(self.host.session.roll["title"], Qt.TextElideMode.ElideRight, max(60, maximum))
        )

    def mode(self, pending):
        for item in (*self.standard, self.back, self.seam, self.prev, self.next):
            item.setVisible(not pending)
        for item in self.trial:
            item.setVisible(pending)
        self.stack.setCurrentWidget((self.profiles or self.table or self.desk) if pending else self.desk)
        self.layout_header()

    def close_previews(self):
        self.desk.scale.click.stop()
        self.desk.entry.hide()
        self.delay.stop()
        if self.crop_flow:
            self.crop_flow.queue.cancel()
        if self.profiles:
            self.profiles.cancel()
        self.live.close()
        if self.table:
            self.grid_queue.cancel()

    def refresh(self):
        self.row = self.host.session.frames[self.index]
        self.saved = latest_settings(self.row)
        profile = Profile.read(self.row, self.saved)
        self.bw = profile.mono
        self.desk.set_profile(profile)
        self.baseline_settings = crop.proof_settings(self.row, self.saved)
        self.desk.load(controls(self.row, self.saved))
        self.show_proof(False)
        self.request(self.saved)

    def show_proof(self, on):
        self.showing = on
        self.desk.flag.setVisible(on)
        self.status.setVisible(self.loading and not on and not self.delay.isActive())
        self.baseline.setChecked(on)
        tip = tr("Show Print") if on else tr("Show Proof")
        self.baseline.setAccessibleName(tip)
        action_tip(self.baseline, tip, "loupe")
        self.desk.show_photo(self.proof if on else self.print)

    def toggle_proof(self):
        self.show_proof(not self.showing)

    def set_loading(self, loading):
        if self.loading == loading:
            return
        self.loading = loading
        if loading:
            self.delay.start(240)
        else:
            self.delay.stop()
            self.status.hide()
        for item in self.desk.buttons:
            if item.objectName() in ("strip", "wheel", "pick", "crop", "profile"):
                item.setEnabled(not loading)

    def request(self, saved, *, dragging=False):
        row = self.row
        edge = DRAG_EDGE if dragging else PRINT_EDGE
        key = preview_key(row, saved, PRINT_EDGE)
        baseline = self.baseline_settings if "crop_proof_sha256" in saved else row["history"][0]["settings"]
        cached = self.proof if saved == baseline else None
        if self.settled and key == self.settled[0]:
            cached = self.settled[1]
        if cached is not None:
            self.live.reset()
            self.set_loading(False)
            if self.settled is None:
                self.live.prepare(row, saved)
            self.print = cached
            if not dragging:
                self.settled = (key, self.print)
            if not self.showing:
                self.desk.show_photo(self.print)
            return
        self.set_loading(True)

        def ready(data, latest):
            if not latest and dragging != self.desk.scale.dial.isSliderDown():
                return
            try:
                image = photo(data)
            except ValueError as exc:
                if latest:
                    failed(str(exc))
                return
            self.print = image
            self.delay.stop()
            self.status.hide()
            if latest:
                if not dragging:
                    self.settled = (key, image)
                self.set_loading(False)
            if not self.showing:
                self.desk.show_photo(image)

        def failed(message):
            self.set_loading(False)
            self.show_proof(True)
            SafelightAlert.warning(self.host, tr("Preview failed"), message)

        self.live.request(row, saved, edge, ready, failed)

    def adjust(self, title, name, value, commit):
        if self.showing:
            self.show_proof(False)
        proposed = adjust(self.row, self.saved, **{name: value})
        if commit:
            if proposed == self.saved:
                self.desk.load(controls(self.row, self.saved))
                self.request(self.saved)
            else:
                self.host.change(title, proposed)
        else:
            self.request(proposed, dragging=True)

    def open_crop(self):
        if not self.profiles and not self.table and not self.crop_flow and not self.loading:
            self.show_proof(False)
            CropFlow(self).open()

    def start(self, kind):
        if self.profiles or self.crop_flow or self.table or self.loading or (self.bw and kind == "color"):
            return
        self.show_proof(False)
        if kind == "profile":
            self.compare.setText(tr("Compare"))
            self.compare.setIcon(symbol("split"))
            self.compare.setAccessibleName(tr("Compare"))
            action_tip(self.compare, tr("Compare"), "compare")
            self.compare.setCheckable(True)
            self.profiles = ProfileTable(self, PreviewQueue, PRINT_EDGE)
            self.stack.addWidget(self.profiles)
            self.mode(True)
            self.host.page.setFocus()
            return
        self.draft = EditDraft.start(self.host.session.roll, self.index)
        if kind == "pick":
            from safelight_app.pick_dialog import pick_better

            result = pick_better(self.host, self.row, self.draft.settings, self.live)
            if result is not None and result != self.draft.settings:
                self.host.change(tr("Pick Better"), result, self.draft)
            return
        self.kind = self.previous = None
        self.table = ProofTable(self, self.print, self.bw)
        self.stack.addWidget(self.table)
        self.grid_queue = PreviewQueue(self.table, pool=self.live.pool)
        self.table.select.connect(self.choose)
        self.table.change_tool.connect(self.load_grid)
        self.table.compare.connect(self.toggle_compare)
        self.table.changed.connect(self.sync_actions)
        self.table.help_requested.connect(self.help)
        self.saved_config = print_base(self.row, self.saved)
        self.dirty = False
        self.mode(True)
        self.load_grid(kind)

    def load_grid(self, kind):
        table = self.table
        assert table and self.draft
        if kind == "color" and self.bw:
            return
        if self.kind == kind:
            table.refresh()
            return
        if table.images:
            self.previous = self.kind, self.choices, table.images
        self.kind = kind
        row = self.row
        saved = self.draft.settings
        self.choices = choices = comparisons.grid(row, saved, kind)
        table.index = comparisons.cell_index(row, saved, kind)
        table.nearest = comparisons.nearest_cell(row, saved, kind)
        table.tone = kind == "tone"
        table.images = []
        table.refresh()

        def failed(message):
            if self.previous:
                self.kind, self.choices, table.images = self.previous
                self.previous = None
                table.tone = self.kind == "tone"
                table.index = comparisons.cell_index(row, saved, self.kind)
                table.nearest = comparisons.nearest_cell(row, saved, self.kind)
                table.refresh()
            else:
                self.discard()
            SafelightAlert.warning(self.host, tr("Preview failed"), message)

        def ready(images):
            try:
                if len(images) != len(choices):
                    raise ValueError(tr("Preview failed"))
                table.images = [photo(data) for data in images]
                self.previous = None
            except ValueError as exc:
                failed(str(exc))
                return
            table.refresh()

        # Each grid overwrites both axes. Its first cell identifies all the settings that remain.
        key = kind, preview_key(row, choices[0], GRID_EDGE)
        self.grid_queue.request_batch(key, partial(self.live.comparisons, row, choices, GRID_EDGE), ready, failed)

    def choose(self, index):
        table = self.table
        assert table and self.draft
        if not table.images or table.review or table.holding or table.index == index:
            return
        choice = self.choices[index]
        self.dirty = print_base(self.row, choice) != self.saved_config
        self.draft = self.draft.propose(choice if self.dirty else self.saved)
        table.nearest = table.index = index
        table.preview = table.images[index] if self.dirty else self.print
        table.refresh_selection()
        self.sync_actions()

    def sync_actions(self):
        table = self.table
        assert table
        self.compare.setEnabled(self.dirty and bool(table.images))
        self.apply.setEnabled(self.dirty and bool(table.images))
        text = tr("Back to {view}", view=table.view_name()) if table.review else tr("Compare")
        self.compare.setText(text)
        self.compare.setAccessibleName(text)
        action_tip(self.compare, text, "compare")
        self.compare.setIcon(symbol("back" if table.review else "split"))

    def toggle_compare(self):
        if self.profiles and self.compare.isEnabled():
            self.profiles.split = not self.profiles.split
            self.profiles.sync()
        elif self.crop_flow:
            self.crop_flow.preview()
        elif self.table and self.compare.isEnabled():
            self.table.toggle_review()

    def commit(self):
        if self.profiles:
            panel = self.profiles
            title = tr("Print Profile") + " · " + panel.selected.title
            if self.apply.isEnabled() and self.host._commit_edits(title, [panel.draft]):
                self.print = panel.preview.image.image
                self.settled = preview_key(self.row, panel.draft.settings, PRINT_EDGE), self.print
                self.discard()
                self.refresh()
            return
        if self.crop_flow:
            self.crop_flow.apply()
            return
        if not self.table or not self.draft or not self.dirty or not self.table.images:
            return
        cfg = print_base(self.row, self.draft.settings).exposure
        old = self.saved_config.exposure
        if (cfg.density, cfg.grade) != (old.density, old.grade):
            name = tr("Tone and Color") if (cfg.wb_magenta, cfg.wb_yellow) != (old.wb_magenta, old.wb_yellow) else tr("Test Strip")
        else:
            name = tr("Color Wheel")
        if self.host._commit_edits(name, [self.draft]):
            self.print = self.table.preview
            self.discard()
            self.refresh()

    def discard(self):
        if self.profiles:
            panel, self.profiles = self.profiles, None
            panel.cancel()
            self.compare.setChecked(False)
            self.compare.setCheckable(False)
            self.mode(False)
            self.stack.removeWidget(panel)
            panel.deleteLater()
            self.host.page.setFocus()
            return
        if self.crop_flow:
            self.crop_flow.cancel()
            return
        self.grid_queue.cancel()
        table, self.table = self.table, None
        assert table
        self.mode(False)
        self.stack.removeWidget(table)
        table.deleteLater()
        self.choices = []
        self.previous = self.draft = None
        self.host.page.setFocus()

    def options(self):
        desk = self.desk
        popup = menu(self)
        popup.set_caption(self.number + "   /   " + self.row["asset"]["name"])
        popup.item("settings", "info", self.details)
        if self.showing:
            popup.item("loupe", symbol("proof"), self.toggle_proof, caption=tr("Show Print"))
        elif self.saved != self.baseline_settings:
            popup.item("restore_proof", symbol("reset"), self.restore)
        popup.addSeparator()
        in_group = desk.group and not desk.position.folded
        popup.item(
            "collapse" if in_group else "escape",
            symbol("filters" if desk.position.folded else "minus"),
            desk.toggle,
            caption=tr("Expand Tools") if desk.position.folded else tr("Collapse Tools"),
        )
        if in_group:
            popup.item("escape", "back", desk.close_group, caption=tr("Back to Tools"))
        if desk.position.edge != "bottom" or desk.position.floating is not None or desk.position.along != 0.5:
            popup.item("reset_tools", symbol("reset"), partial(desk.dock, "bottom"))
        popup.addSeparator()
        popup.item("keys", "keys", self.shortcuts)
        popup.item("feedback", "note", self.host.report, caption=tr("Feedback"))
        show_menu(popup, self.more, align_right=True)

    def restore(self):
        dialog = SafelightAlert(self.host, tr("Restore Proof"))
        dialog.paragraph(tr("Save the Straight Proof with the current crop as a new print version?"))
        if dialog.run(tr("Restore")):
            self.host.change(tr("Restore Proof"), self.baseline_settings)

    def details(self):
        dialog = SafelightAlert(self.host, tr("Print Settings"))
        dialog.paragraph(self.row["asset"]["name"] + f"   /   V{len(self.row['history']) - 1}")
        dialog.paragraph(tr("Print Profile") + "    " + self.desk.profile_title)
        settings = controls(self.row, self.saved)
        for name, dial in self.desk.dials.items():
            if self.bw and name in ("warmth", "tint", "cyan", "color_intensity"):
                continue
            dialog.paragraph(dial.title + "    " + signed(round(getattr(settings, name), 2)))
        dialog.run()

    def shortcuts(self):
        dialog = SafelightAlert(self.host, tr("Keyboard Shortcuts"))
        for action, title in (
            ("loupe", tr("Show Proof")),
            ("prev", tr("Previous frame")),
            ("next", tr("Next frame")),
            ("left", tr("Rotate left")),
            ("right", tr("Rotate right")),
            ("flip", tr("Flip horizontal")),
            ("vertical", tr("Flip vertical")),
            ("escape", tr("Collapse Tools")),
            ("print_tools", tr("Print")),
            ("compare", tr("Color")),
            ("split", tr("Finish")),
            ("accept", tr("Enter Value")),
            ("scale_min", tr("Minimum")),
            ("scale_max", tr("Maximum")),
        ):
            if action != "compare" or not self.bw:
                dialog.paragraph(display_key(key_for("safelight_" + action)) + "     " + title)
        if self.desk.group and not self.desk.position.folded:
            for action, name in zip(SELECT_ROW, self.desk.names(self.desk.group)):
                dialog.paragraph(display_key(key_for("safelight_" + action)) + "     " + self.desk.dials[name].caption)
        dialog.run()

    def help(self):
        if self.table:
            anchor = self.table.more if self.table.review else self.table.info
            message = self.table.hint()
        else:
            anchor = self.desk.info
            dial = self.desk.scale.dial
            message = dial.toolTip()
            if self.desk.active == "warmth":
                message += " " + tr("Warmth and Yellow use the same setting.")
            if self.desk.active == "tint":
                message += " " + tr("Tint and Magenta use the same setting.")
            message += f"\n{signed(dial.minimum())} … {signed(dial.maximum())}   " + tr("Select the number to type a value.")
        self.host.review_tips.show_help(anchor, message)

    def large_step(self, action):
        if self.crop_flow and action in ARROWS:
            dx, dy = ARROWS[action]
            self.crop_flow.handle(action, (dx * 10, dy * 10))
            return True
        if self.table or action not in ARROWS:
            return False
        focus = self.host.focusWidget()
        if focus is not self.desk.scale and focus not in self.desk.dials.values():
            return False
        dx, dy = ARROWS[action]
        dial = self.desk.scale.dial if focus is self.desk.scale else focus
        if self.desk.scale.origin is not None:
            return True
        self.desk.activate(dial.objectName())
        dial.setValue(dial.value() + 10 * (dx - dy))
        return True

    def handle(self, action):
        focus = self.host.focusWidget()
        if isinstance(focus, QAbstractButton) and self.isAncestorOf(focus):
            if action == "loupe":
                return False  # Qt activates the focused button on Space release.
            if action == "accept":
                focus.click()
                return True
        if self.profiles:
            if action == "escape":
                self.discard()
            elif action in ("compare", "loupe"):
                self.toggle_compare()
            elif action == "accept":
                self.commit()
            elif action in ("prev", "next"):
                self.profiles.step(ARROWS[action][0])
            elif action == "roll_default":
                self.profiles.roll_default()
            return True
        if self.crop_flow:
            if action in ARROWS and self.crop_flow.view and self.crop_flow.view.aspect.hasFocus():
                return False
            self.crop_flow.handle(action, ARROWS.get(action))
            return True
        table = self.table
        if table:
            if action == "loupe":
                table.hold(True)
            elif action == "escape":
                if table.holding:
                    table.hold(False)
                elif table.review:
                    table.toggle_review()
                elif table.view != "direct":
                    table.set_view("direct")
                else:
                    self.discard()
            elif not table.holding:
                if action == "keys":
                    self.help()
                elif action == "compare":
                    self.toggle_compare()
                elif action == "accept":
                    self.commit() if table.review else self.toggle_compare()
                elif action in ARROWS:
                    table.step(*ARROWS[action])
                elif not table.review and action in ("direct", "detail_grid", "full_frames"):
                    table.set_view({"direct": "direct", "detail_grid": "loupe", "full_frames": "frames"}[action])
                elif table.review and action == "split":
                    table.toggle_split()
            return True
        desk = self.desk
        if desk.scale.origin is not None:
            if action == "escape":
                desk.scale.cancel_drag()
            return True
        desk.scale.commit_click()
        if action == "profile":
            self.start("profile")
        elif action == "crop":
            self.open_crop()
        elif action in ("print_tools", "compare", "split"):
            desk.open_group({"print_tools": "print", "compare": "color", "split": "finish"}[action])
        elif action in SELECT_ROW and desk.group and not desk.position.folded:
            names = desk.names(desk.group)
            index = SELECT_ROW.index(action)
            if index < len(names):
                desk.activate(names[index])
        elif action in ("accept", "scale_min", "scale_max") and (focus is desk.scale or focus in desk.dials.values()):
            if focus is not desk.scale:
                desk.activate(focus.objectName())
            dial = desk.scale.dial
            if action == "accept":
                desk.edit_value()
            else:
                dial.setValue(dial.minimum() if action == "scale_min" else dial.maximum())
        elif action == "keys":
            self.shortcuts()
        elif action == "escape":
            if self.desk.group and not self.desk.position.folded:
                self.desk.close_group()
            else:
                self.desk.toggle()
        elif action == "loupe":
            self.toggle_proof()
        elif action in ARROWS:
            dx, dy = ARROWS[action]
            if focus is self.desk.scale or focus in self.desk.dials.values():
                dial = self.desk.scale.dial if focus is self.desk.scale else focus
                if dial is not self.desk.scale.dial:
                    self.desk.activate(dial.objectName())
                dial.setValue(dial.value() + dx - dy)
            elif focus in desk.scopes.values():
                return False
            elif focus is self.desk.grip:
                self.desk.dock({"prev": "left", "next": "right", "up": "top", "down": "bottom"}[action])
            elif dx:
                self.host.step(dx)
        else:
            return False
        return True

    def event(self, event):
        if event.type() == QEvent.Type.WindowDeactivate and hasattr(self, "desk"):
            if self.table:
                self.table.hold(False)
            else:
                self.desk.scale.cancel_drag()
        return super().event(event)
