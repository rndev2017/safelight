"""Compare NegPy profiles on one pending print."""

from functools import partial

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPen
from PyQt6.QtWidgets import QFrame, QSizePolicy, QVBoxLayout, QWidget

from negpy.kernel.system.i18n import tr
from safelight_app.edits import EditDraft
from safelight_app.previews import preview_key
from safelight_app.profiles import Profile, filter_names, profile_groups
from .widgets import CENTER, INK, PAPER, SECONDARY, button, fit, image_rect, label, painter, photo, row


class Picture(QWidget):
    def __init__(self, image=None):
        super().__init__()
        self.image = image
        self.marked = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        if self.image is not None:
            p = painter(self)
            area = fit(QRectF(self.rect()), self.image.width() / self.image.height())
            p.drawPixmap(area, self.image, image_rect(self.image))
            if self.marked:
                circle = QRectF(area.right() - 27, area.top() + 5, 21, 21)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(PAPER))
                p.drawEllipse(circle)
                p.setPen(QPen(QColor(INK), 1.8))
                center = circle.center()
                p.drawLine(center + QPointF(-5, 0), center + QPointF(-1, 4))
                p.drawLine(center + QPointF(-1, 4), center + QPointF(5, -4))


class ProfileTable(QWidget):
    def __init__(self, editor, queue, edge):
        super().__init__(editor)
        self.edge = edge
        self.editor = editor
        self.draft = EditDraft.start(editor.host.session.roll, editor.index)
        self.saved = Profile.read(editor.row, editor.saved)
        self.selected = self.saved
        self.groups = profile_groups(not editor.host.session.roll["bw"])
        self.thumbs = queue(self, pool=editor.live.pool)
        self.large = queue(self, pool=editor.live.pool)
        self.tiles = {}
        self.split = True
        self.setObjectName("profileTable")
        self.setStyleSheet(f"QWidget#profileTable {{background:{INK}}}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 10)
        layout.setSpacing(12)
        views = row(gap=18)
        layout.addLayout(views, 1)
        self.current = QWidget()
        self.preview = QWidget()
        for pane in (self.current, self.preview):
            views.addWidget(pane, 1)
            box = QVBoxLayout(pane)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(12)
            pane.image = Picture(editor.print)
            box.addWidget(pane.image, 1)
            pane.caption = label("")
            pane.caption.setAlignment(CENTER)
            box.addWidget(pane.caption)
        self.current.caption.setText(tr("Current print") + "   ·   " + self.saved.title)
        tray = QFrame()
        tray.setObjectName("profileTray")
        tray.setStyleSheet("QFrame#profileTray {background:#1e1e1d;border:1px solid #44413e;border-radius:12px}")
        tray.setMaximumWidth(1120)
        tray.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        rail = row()
        rail.addWidget(tray)
        layout.addLayout(rail)
        body = QVBoxLayout(tray)
        body.setContentsMargins(14, 10, 14, 12)
        tabs = row()
        body.addLayout(tabs)
        self.heading = label(tr("Print Profile"), "font:25px Newsreader;padding-top:5px")
        tabs.addWidget(self.heading)
        tabs.addStretch()
        self.tabs = {}
        for name in self.groups:
            tab = button("profile_group", name, partial(self.show_group, name), text=True, check=True, size=32)
            tab.setText(name.replace("&", "&&"))
            self.tabs[name] = tab
            tabs.addWidget(tab)
        tabs.addStretch()
        self.reset = button("roll_default", tr("Roll Default"), self.roll_default, text=True)
        tabs.addWidget(self.reset)
        self.strip = row(gap=8)
        body.addLayout(self.strip)
        self.hint = label("", f"font-size:12px;color:{SECONDARY}")
        self.hint.setAlignment(CENTER)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.show_group(self.group_for(self.saved))
        self.select(self.saved)

    def group_for(self, profile):
        return next((name for name, choices in self.groups.items() if profile in choices), next(iter(self.groups)))

    def roll_default(self):
        row_data = self.editor.row
        default = Profile.read(row_data, row_data["history"][0]["settings"])
        self.show_group(self.group_for(default))
        self.select(default)

    def show_group(self, name):
        for group, tab in self.tabs.items():
            tab.setChecked(group == name)
        self.thumbs.cancel()
        for tile in self.tiles.values():
            self.strip.removeWidget(tile)
            tile.hide()
            tile.deleteLater()
        self.tiles.clear()
        for choice in self.groups[name]:
            title = filter_names()[choice.filter] if name == tr("B&W Filters") else choice.title
            tile = button("profile_choice", title, partial(self.select, choice), text=True, check=True)
            tile.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            tile.setMaximumWidth(210)
            tile.setText("")
            tile.setChecked(choice == self.selected)
            box = QVBoxLayout(tile)
            box.setContentsMargins(6, 6, 6, 6)
            box.setSpacing(5)
            tile.image = Picture()
            tile.image.marked = choice == self.selected
            tile.image.setStyleSheet("background:transparent")
            box.addWidget(tile.image, 1)
            tile.caption = label(title, "font-size:13px")
            tile.caption.setAlignment(CENTER)
            tile.caption.setWordWrap(True)
            tile.caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            box.addWidget(tile.caption)
            self.tiles[choice] = tile
            self.strip.addWidget(tile, 1)
            self.render(choice, tile, 420, self.thumbs, str(len(self.tiles)))
        self.fit_tiles()

    def resizeEvent(self, event):
        self.fit_tiles()

    def fit_tiles(self):
        self.heading.setVisible(
            self.width()
            > self.heading.sizeHint().width() + sum(b.sizeHint().width() for b in self.tabs.values()) + self.reset.sizeHint().width() + 130
        )
        width = min(210, (min(1120, self.width() - 48) - 28) // len(self.tiles) - 8)
        height = min(182, max(106, min(self.height() // 4, width * 2 // 3 + 42)))
        for tile in self.tiles.values():
            tile.setFixedHeight(height)

    def render(self, choice, target, edge, queue, channel):
        editor = self.editor
        saved = choice.settings(editor.row, editor.saved)

        def failed(message):
            target.caption.setText(tr("Preview failed"))
            target.setToolTip(message)
            if target is self.preview:
                self.hint.setText(tr("Preview failed: {error}", error=message))

        def ready(data):
            try:
                target.image.image = photo(data)
            except ValueError as exc:
                failed(str(exc))
                return
            target.image.update()
            if target is self.preview:
                self.draft = self.draft.propose(saved)
                self.sync()

        if choice == self.saved:
            target.image.image = editor.print
            target.image.update()
            return
        key = preview_key(editor.row, saved, edge)
        queue.request(channel, key, partial(editor.live.renderer.render, editor.row, saved, edge), ready, failed)

    def select(self, choice):
        self.selected = choice
        self.preview.setToolTip("")
        for profile, tile in self.tiles.items():
            tile.setChecked(profile == choice)
            tile.image.marked = profile == choice
            tile.image.update()
        self.preview.image.image = None
        self.preview.image.update()
        if choice == self.saved:
            self.large.cancel()
            self.preview.image.image = self.editor.print
        self.sync()
        if choice != self.saved:
            self.render(choice, self.preview, self.edge, self.large, "preview")

    def sync(self):
        changed = self.selected != self.saved
        ready = self.preview.image.image is not None
        self.current.setVisible(changed and self.split)
        self.editor.apply.setEnabled(changed and ready)
        self.editor.compare.setEnabled(changed and ready)
        self.editor.compare.setChecked(changed and self.split)
        caption = tr("Preview") if changed else tr("Current print")
        self.preview.caption.setText(caption + "   ·   " + self.selected.title if ready else tr("Rendering print…"))
        if not changed:
            self.hint.setText(tr("Choose a profile to compare it with your print."))
        elif self.selected.mono and not self.editor.host.session.roll["bw"]:
            self.hint.setText(tr("Switch back to color to use your color adjustments."))
        else:
            self.hint.setText(tr("Only frame {number} changes.", number=f"{self.editor.index + 1:02}"))

    def step(self, delta):
        choices = list(self.tiles)
        i = (choices.index(self.selected) + delta) % len(choices) if self.selected in choices else 0
        self.select(choices[i])

    def cancel(self):
        self.large.cancel()
        self.thumbs.cancel()
