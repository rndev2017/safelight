"""Safelight contact sheet, viewer and review controls."""

from functools import partial

from PyQt6.sip import isdeleted
from PyQt6.QtCore import QDate, QEvent, QLocale, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap, QTextLayout
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from PIL.ImageQt import ImageQt

from negpy.desktop.view.confirm import confirm_delete_unloaded
from negpy.desktop.view.shortcut_registry import SAFELIGHT_ACTIONS, key_for, display_key, tooltip_with_shortcut
from negpy.desktop.view.styles import templates
from negpy.desktop.view.styles.theme import THEME
from negpy.kernel.system.i18n import tr
from safelight_view import SafelightDialog, SafelightAlert, ART, INK, PAPER, RULE, SECONDARY
from safelight_app.review import FILTERS, DECISIONS
from safelight_marks import pencil
from safelight_shortcuts import ShortcutBrowser, keycaps

CENTER = Qt.AlignmentFlag.AlignCenter
SYMBOLS = {"keep": ("keep", "check"), "reject": ("reject", "x"), "": ("clear", "erase")}
ORIENTATION = {"left": -1, "right": 1, "flip": 0, "vertical": 2}
PANEL = "#222220"
EDGE = "#47443f"
FOCUS = "#cdb491"
ACTION_HINTS = {
    "sheet": tr("Return to contact sheet"),
    "flip": tr("Flip horizontally"),
    "vertical": tr("Flip vertically"),
    "undo": tr("Undo decision"),
    "all": tr("Select all visible frames"),
}


def description(action):
    return SAFELIGHT_ACTIONS["safelight_" + action].description


def key(action):
    return key_for("safelight_" + action)


def icon(name):
    return QIcon(str(ART / "review" / f"{name}.svg"))


def text(value, style=""):
    widget = QLabel(value)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setIndent(0)
    if style:
        widget.setStyleSheet(style)
    return widget


def row(parent=None, gap=8):
    layout = QHBoxLayout(parent)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(gap)
    return layout


def separator(vertical=False):
    rule = QFrame()
    if vertical:
        rule.setFixedSize(1, 20)
    else:
        rule.setFixedHeight(1)
    rule.setStyleSheet(f"background:{RULE}")
    return rule


class ReviewTips(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.source = self.bubble = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.show_tip)
        QApplication.instance().installEventFilter(self)

    def hide_tip(self):
        self.timer.stop()
        self.source = None
        if self.bubble:
            self.bubble.hide()
            self.bubble.deleteLater()
            self.bubble = None

    def eventFilter(self, obj, event):
        kind = event.type()
        if self.source is not None:
            if kind in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.KeyPress,
                QEvent.Type.Shortcut,
                QEvent.Type.Wheel,
                QEvent.Type.WindowDeactivate,
            ):
                self.hide_tip()
            elif obj is self.source and kind in (QEvent.Type.Hide, QEvent.Type.Leave, QEvent.Type.FocusOut):
                self.hide_tip()
            elif obj is self.window and kind == QEvent.Type.Resize:
                self.hide_tip()
        if kind not in (QEvent.Type.Enter, QEvent.Type.FocusIn, QEvent.Type.ToolTip):
            return False
        if not isinstance(obj, QWidget) or obj.window() is not self.window or not obj.toolTip():
            return False
        if obj is not self.window.feedback and self.window.mode not in ("Review", "Loupe", "Contact sheet"):
            return False
        if kind == QEvent.Type.ToolTip:
            return True
        if obj.objectName() == "filter":
            return False
        if kind == QEvent.Type.FocusIn and event.reason() not in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            return False
        self.hide_tip()
        self.source = obj
        self.timer.start(420)
        return False

    def show_tip(self):
        source = self.source
        if source is None or isdeleted(source) or not source.isVisible() or not source.isEnabled():
            return
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            return
        if source is self.window.feedback:
            label, action = tr("New feedback"), "feedback"
        else:
            label, action = source.property("tipLabel"), source.property("tipAction")
        keys = keycaps(key(action)) if action else ()
        self.bubble = bubble = self.make_bubble(label or source.toolTip(), keys, source.property("tipNote"))
        anchor = source.mapTo(self.window, QPoint())
        x = anchor.x() + (source.width() - bubble.width()) // 2
        y = anchor.y() - bubble.height() - 8
        if y < 8:
            y = anchor.y() + source.height() + 8
        bubble.move(max(10, min(x, self.window.width() - bubble.width() - 10)), min(y, self.window.height() - bubble.height() - 8))
        bubble.raise_()
        bubble.show()

    def make_bubble(self, label, keys, note):
        bubble = QFrame(self.window)
        bubble.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        bubble.setObjectName("reviewTip")
        bubble.setStyleSheet(f"""
            QFrame#reviewTip {{border:1px solid #504d47; border-radius:8px; background:#2b2a28}}
            QLabel {{background:transparent; color:{PAPER}; font-size:{THEME.font_size_base}px; font-weight:500}}
            QLabel#keycap {{font-size:{THEME.font_size_small}px; background:#393734; border:1px solid #524f49;
                border-radius:4px; padding:0 5px}}
        """)
        shadow = QGraphicsDropShadowEffect(bubble)
        shadow.setOffset(0, 4)
        shadow.setBlurRadius(16)
        shadow.setColor(QColor(0, 0, 0, 96))
        bubble.setGraphicsEffect(shadow)
        content = row(bubble, 3)
        content.setContentsMargins(*((11, 6, 7, 6) if keys else (11, 8, 11, 8)))
        words = QVBoxLayout()
        words.setSpacing(3)
        content.addLayout(words)
        if keys:
            content.addSpacing(9)
        for binding in keys:
            cap = text(binding)
            cap.setObjectName("keycap")
            cap.setAlignment(CENTER)
            cap.setMinimumWidth(21)
            cap.setFixedHeight(21)
            content.addWidget(cap)
        title = text(label)
        words.addWidget(title)
        bubble.ensurePolished()
        available = max(80, 300 - (bubble.sizeHint().width() - title.sizeHint().width()))
        fm = title.fontMetrics()
        if fm.horizontalAdvance(title.text()) > available:
            if keys:
                title.setFixedWidth(available)
                title.setWordWrap(True)
            else:
                title.setText(fm.elidedText(label, Qt.TextElideMode.ElideMiddle, available))
        if note:
            excerpt = text("", f"color:{SECONDARY};font-weight:400")
            words.addWidget(excerpt)
            excerpt.ensurePolished()
            note = " ".join(note.split())
            layout = QTextLayout(note, excerpt.font())
            layout.beginLayout()
            lines = []
            for _ in range(3):
                line = layout.createLine()
                if not line.isValid():
                    break
                line.setLineWidth(available)
                end = line.textStart() + line.textLength() if len(lines) < 2 else len(note)
                lines.append(excerpt.fontMetrics().elidedText(note[line.textStart() : end].strip(), Qt.TextElideMode.ElideRight, available))
            layout.endLayout()
            excerpt.setText("\n".join(lines))
        bubble.adjustSize()
        return bubble


def control(action, callback, *, glyph="", caption=None, primary=False, compact=False):
    label = description(action) if caption is None else caption
    hint = ACTION_HINTS.get(action, description(action))
    binding = "escape" if action == "sheet" else action
    tip = tooltip_with_shortcut(hint, "safelight_" + binding)
    btn = templates.labeled_action("", label, tip)
    btn.setObjectName(action)
    btn.setProperty("tipLabel", hint)
    btn.setProperty("tipAction", binding)
    btn.setAccessibleName(label or description(action))
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    btn.setToolTip(tip)
    btn.setFixedHeight(28 if compact else 38)
    if glyph:
        btn.setIcon(icon(glyph))
        btn.setIconSize(QSize(16, 16) if compact else QSize(19, 19))
    if not label and action != "loupe":
        btn.setFixedWidth(29 if compact else 37)
    bg, fg = (PAPER, INK) if primary else ("transparent", SECONDARY if not label else PAPER)
    btn.setStyleSheet(f"""
        QPushButton {{background:{bg};color:{fg};padding:0 {15 if primary else 10 if label else 0}px;
        font-weight:{600 if primary else 500};border:1px solid transparent;border-radius:7px}}
        QPushButton:hover {{background:{"white" if primary else "#302f2d"}}}
        QPushButton:focus {{border-color:{FOCUS}}}
        QPushButton:disabled {{color:#78746f;background:transparent}}
    """)
    btn.clicked.connect(lambda: callback())
    return btn


def symbol(action, callback, glyph="", compact=False):
    return control(action, callback, glyph=glyph or action, caption="", compact=compact)


def orient(layout, window, enabled=True):
    for action, n in ORIENTATION.items():
        if n == 0:
            layout.addWidget(separator(True))
        btn = symbol(action, partial(window.turn, n))
        btn.setEnabled(enabled)
        layout.addWidget(btn)


def decision_button(window, status):
    selected = window.session.current_frame["status"] == status
    label = (tr("Kept") if status == "keep" else tr("Rejected")) if selected else description(status)
    btn = control(status, partial(window.decide, status), caption=label)
    btn.setFixedSize(110 if window.width() < 1030 else 124, 42)
    btn.setText("")
    inside = row(btn)
    inside.setAlignment(CENTER)
    if selected:
        stamp = pencil((54 if status == "keep" else 42, 42), status, 1)
        pix = QPixmap.fromImage(ImageQt(stamp))
        pix.setDevicePixelRatio(2)
        mark = text("")
        mark.setPixmap(pix)
        inside.addWidget(mark)
        btn.setEnabled(False)
    inside.addWidget(text(label))
    if not selected:
        cap = text(display_key(key(status)), f"color:{SECONDARY};font:12px Menlo;border:1px solid {EDGE};border-radius:4px")
        cap.setFixedSize(21, 21)
        cap.setAlignment(CENTER)
        inside.addWidget(cap)
    btn.setStyleSheet(f"""
        QPushButton{{background:{PANEL};border:1px solid {EDGE};border-radius:7px;padding:0}}
        QPushButton:hover{{background:#302f2d}}
        QPushButton:focus{{border-color:{FOCUS}}}
        QPushButton:disabled{{background:{PAPER};border-color:{PAPER}}}
        QLabel{{background:transparent;color:{INK if selected else PAPER};font-weight:{600 if selected else 500}}}
    """)
    return btn


def roll_identity(roll, thumb, *, include_date=False):
    identity = row(gap=18)
    if thumb is not None:
        cover = text("")
        cover.setFixedSize(96, 64)
        cover.setAlignment(CENTER)
        image = thumb.scaled(192, 128, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        image.setDevicePixelRatio(2)
        cover.setPixmap(image)
        identity.addWidget(cover)
    details = QVBoxLayout()
    details.setSpacing(6)
    details.setAlignment(Qt.AlignmentFlag.AlignVCenter)
    title = text(roll["title"], "font-size:16px;font-weight:600")
    title.setWordWrap(True)
    title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    title.setMaximumHeight(48)
    title.setToolTip(roll["title"])
    details.addWidget(title)
    frames = roll["frames"]
    if include_date:
        date = QDate.fromString(roll.get("date") or "", Qt.DateFormat.ISODate)
        counts = tr("{count} frames", count=len(frames)) if len(frames) != 1 else tr("1 frame")
        if date.isValid():
            counts = QLocale().toString(date, "MMM d, yyyy") + " · " + counts
    else:
        counts = tr("{total} frames · {kept} keepers", total=len(frames), kept=sum(f["status"] == "keep" for f in frames))
    details.addWidget(text(counts, f"color:{SECONDARY};font-size:13px"))
    identity.addLayout(details, 1)
    return identity


def confirm_unload(window, roll, thumb):
    dialog = SafelightAlert(window, tr("Unload this roll?"))
    dialog.body.addLayout(roll_identity(roll, thumb))
    dialog.paragraph(
        tr("This hides the roll from your archive until you restore it.") + "\n" + tr("Your scans, proofs and edits stay on disk.")
    )
    return dialog.run(tr("Unload"), safe_cancel=True)


def unloaded_rolls(window, entries):
    dialog = SafelightDialog(window, description("unloaded"), width=SafelightDialog.LIST)
    dialog.body.setContentsMargins(dialog.INSET, 4, dialog.INSET, 4)
    area = QScrollArea()
    area.setStyleSheet(SCROLL_STYLE + "QScrollArea {background:transparent}")
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    body = QWidget()
    body.setObjectName("rollList")
    body.setStyleSheet("QWidget#rollList {background:#1e1e1d}")
    layout = QVBoxLayout(body)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    area.setWidget(body)
    dialog.body.addWidget(area)
    choice = None

    def choose(index, delete=False):
        nonlocal choice
        choice = index, delete
        dialog.accept()

    for index, (roll, thumb) in enumerate(entries):
        if index:
            layout.addWidget(separator())
        item = roll_identity(roll, thumb, include_date=True)
        item.setContentsMargins(0, 20, 0, 20)
        buttons = row(gap=6)
        restore = control("restore", partial(choose, index), caption=tr("Restore"), primary=True)
        trash = symbol("delete_roll", partial(choose, index, True), "trash")
        for btn in (restore, trash):
            btn.setAccessibleName(btn.accessibleName() + " · " + roll["title"])
            buttons.addWidget(btn)
        item.addLayout(buttons)
        layout.addLayout(item)
    area.setFixedHeight(min(layout.sizeHint().height(), dialog.screen().availableGeometry().height() - 80))
    templates.pin_dialog_default(None, scope=dialog)
    area.setFocus()
    dialog.fit()
    try:
        while dialog.exec():
            if not choice or not choice[1]:
                return choice
            confirm = SafelightAlert(window, tr("Delete Roll"))
            confirm.body.addLayout(roll_identity(*entries[choice[0]], include_date=True))
            confirm.body.addWidget(separator())
            if confirm_delete_unloaded(confirm):
                return choice
        return None
    finally:
        dialog.deleteLater()


def file_conflict(window, name):
    SafelightAlert.warning(
        window, tr("File already exists"), tr("This folder already contains {name}. Choose a different name to save your print.", name=name)
    )


def rejection_note(window, index):
    frame = window.session.frames[index]
    dialog = SafelightAlert(window, tr("Frame {number}", number=f"{index + 1:02}"))
    fields = QVBoxLayout()
    fields.setSpacing(6)
    fields.addWidget(text(tr("Rejection note")))
    note = QPlainTextEdit()
    note.setPlaceholderText(tr("Why did you reject this frame?"))
    note.setToolTip(note.placeholderText())
    note.setPlainText(frame["note"])
    note.setFixedHeight(110)
    fields.addWidget(note)
    dialog.body.addLayout(fields)
    note.setFocus()
    if dialog.run(tr("Save")):
        return note.toPlainText().strip()
    return None


def shortcuts(window):
    dialog = ShortcutBrowser(window)
    dialog.exec()
    dialog.deleteLater()


class ReviewMenu(QMenu):
    def __init__(self, window):
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setStyleSheet("""
            QMenu {background:transparent; border:1px solid transparent; padding:5px}
            QMenu::item {height:36px; padding:0 11px}
        """)
        self.setMinimumWidth(236)

    def item(self, action, glyph, callback):
        entry = self.addAction(icon(glyph), description(action))
        hint = display_key(key(action))
        entry.setData(hint)
        entry.triggered.connect(lambda: callback())
        width = self.fontMetrics().horizontalAdvance(entry.text() + hint)
        self.setMinimumWidth(max(self.minimumWidth(), 45 + width + 32))

    def event(self, event):
        if event.type() != QEvent.Type.KeyPress or not self.actions():
            return super().event(event)
        pressed = event.key()
        items = self.actions()
        if pressed == Qt.Key.Key_Home:
            target = items[0]
        elif pressed == Qt.Key.Key_End:
            target = items[-1]
        elif pressed in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Down, Qt.Key.Key_Up):
            if pressed in (Qt.Key.Key_Up, Qt.Key.Key_Backtab) or event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                items.reverse()
            current = self.activeAction()
            target = items[(items.index(current) + 1) % len(items)] if current else items[0]
        else:
            return super().event(event)
        self.setActiveAction(target)
        return True

    def paintEvent(self, event):
        # Use the native hit areas for both pointer and keyboard selection.
        with QPainter(self) as painter:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(QColor("#2c2b29"))
            painter.setPen(QColor("#4b4945"))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
            for entry in self.actions():
                rect = self.actionGeometry(entry)
                if entry == self.activeAction():
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor("#50473b"))
                    painter.drawRoundedRect(rect, 7, 7)
                line = rect.adjusted(11, 0, -11, 0)
                entry.icon().paint(painter, QRect(line.x(), line.y() + (line.height() - 18) // 2, 18, 18))
                painter.setPen(QColor(PAPER))
                painter.drawText(line.adjusted(28, 0, 0, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, entry.text())
                if entry.data():
                    painter.setPen(QColor(SECONDARY))
                    painter.drawText(line, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, entry.data())


def more(window, button):
    menu = ReviewMenu(window)
    menu.item("info", "info", partial(window.metadata, None))
    if window.session.state.surface == "Contact sheet":
        menu.item("print", "print", window.export)
    menu.item("keys", "keys", partial(shortcuts, window))
    pos = button.mapToGlobal(QPoint(button.width() - menu.sizeHint().width(), button.height() + 6))
    menu.exec(pos)
    menu.deleteLater()


def header(window):
    session = window.session
    loupe = session.state.surface == "Loupe"
    top = QWidget()
    top.setFixedHeight(74)
    bar = row(top, 12)
    bar.setContentsMargins(26, 0, 28, 0)
    bar.addWidget(control("sheet" if loupe else "rolls", window.sheet if loupe else window.archive, glyph="back"))
    bar.addWidget(separator(True))
    if loupe:
        bar.addWidget(text(frame_count(window)))
        bar.addStretch()
        orient(bar, window)
    else:
        title = text(session.roll["title"], f"font:31px 'Newsreader';color:{PAPER};padding:5px 0 0")
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title.setToolTip(session.roll["title"])
        bar.addWidget(title, 1)
        if session.state.surface == "Review":
            bar.addWidget(control("sheet", window.sheet, glyph="grid"))
        elif not session.state.selecting:
            keep = session.keepers()
            remaining = session.pending()
            if keep:
                btn = control("keepers", partial(window.edit, keep[0], keep), primary=not remaining)
                bar.addWidget(btn)
            if remaining:
                action = "resume" if session.has_marks() else "guided"
                btn = control(action, window.review, primary=True)
                bar.addWidget(btn)
            if keep or remaining:
                btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
                btn.setIcon(icon("arrow-dark"))
                btn.setIconSize(QSize(19, 19))
        options = symbol("more", lambda: more(window, options))
        bar.addWidget(options)
    window.content.addWidget(top)
    window.content.addWidget(separator())


def frame_count(w):
    return tr("Frame {number} of {total}", number=f"{w.session.state.index + 1:02}", total=len(w.session.frames))


def note_button(w):
    return control(
        "note", partial(w.note, w.session.state.index), caption=tr("Edit Note…") if w.session.current_frame["note"] else tr("Add Note…")
    )


def viewer(w, photo):
    loupe = w.session.state.surface == "Loupe"
    marked = bool(w.session.current_frame["status"])
    if not w.zoom:
        header(w)
        if marked:
            actions = QFrame()
            actions.setObjectName("markActions")
            actions.setStyleSheet(f"""
                QFrame#markActions {{background:#242422;border-radius:6px}}
                QFrame#markActions QPushButton {{font-size:12px;text-decoration:underline;color:{PAPER}}}
            """)
            links = row(actions, 9)
            links.setContentsMargins(10, 0, 10, 0)
            if w.session.note_target(w.session.state.index) is not None:
                links.addWidget(note_button(w))
            links.addWidget(control("clear", partial(w.decide, "")))
            for index in range(links.count()):
                links.itemAt(index).widget().setFixedHeight(30)
            w.content.addWidget(actions, 0, Qt.AlignmentFlag.AlignHCenter)
    stage = row(gap=18)
    top = 6 if marked else 22
    stage.setContentsMargins(24, top if not w.zoom else 4, 24, 22 if not w.zoom else 4)
    w.content.addLayout(stage, 1)
    for action, glyph, step in (("prev", "back", -1), ("next", "next", 1)):
        btn = symbol(action, partial(w.browse, step), glyph)
        btn.setIconSize(QSize(25, 25))
        btn.setFixedSize(44, 56)
        btn.setEnabled(w.session.can_browse(step))
        if step == 1:
            stage.addWidget(photo, 1)
        stage.addWidget(btn)
    if w.zoom:
        return
    w.content.addWidget(separator())
    footer = QWidget()
    footer.setFixedHeight(86)
    footer.setObjectName("reviewFooter")
    footer.setStyleSheet("QWidget#reviewFooter{background:#1b1b1a} QLabel{background:transparent}")
    w.content.addWidget(footer)
    bar = row(footer, 8)
    bar.setContentsMargins(30, 0, 30, 0)
    left = row(gap=4)
    right = row(gap=3)
    bar.addLayout(left, 1)
    if loupe:
        left.addStretch()
        right.addStretch()
    else:
        info = QVBoxLayout()
        info.setSpacing(4)
        info.setAlignment(CENTER)
        info.addWidget(text(frame_count(w), f"font-weight:600;color:{PAPER}"))
        counts = tr(
            "{kept} kept · {rejected} rejected · {left} left",
            kept=w.session.count("Keepers"),
            rejected=w.session.count("Rejected"),
            left=len(w.session.pending()),
        )
        info.addWidget(text(counts, f"color:{SECONDARY};font-size:12px"))
        left.addLayout(info)
        left.addStretch()
        undo = control("undo", w.revert, glyph="undo", caption="" if w.width() < 1030 else tr("Undo"))
        undo.setEnabled(bool(w.session.state.undo))
        bar.addWidget(undo)
        right.addStretch()
        orient(right, w)
        right.addSpacing(56)
    for status in ("reject", "keep"):
        bar.addWidget(decision_button(w, status))
    if not loupe:
        skip = control("skip", w.skip, glyph="arrow")
        skip.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        bar.addWidget(skip)
    bar.addLayout(right, 1)


class Tile(QWidget):
    def __init__(self, w, i):
        super().__init__()
        self.index = i
        self.owner = w
        state = w.session.state
        frame = w.session.frames[i]
        status = frame["status"]
        failed = "error" in frame
        title = tr("Frame {number}", number=f"{i + 1:02}")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        btn = control("loupe", partial(w.open_frame, i), caption="")
        self.photo = btn
        btn.setAccessibleName(
            title + " · " + (tr("Failed") if failed else {"": tr("Unreviewed"), "keep": tr("Kept"), "reject": tr("Rejected")}[status])
        )
        btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        btn.setToolTip(frame["asset"]["name"])
        btn.setProperty("tipLabel", frame["asset"]["name"])
        btn.setProperty("tipAction", "")
        btn.setStyleSheet(f"""
            QPushButton{{padding:0;border:2px solid {PAPER if i in state.selected else "transparent"};background:transparent}}
            QPushButton:focus{{border-color:{FOCUS}}}
        """)
        if not failed:
            btn.setIcon(QIcon(w.thumbnail(i)))
        else:
            btn.setText(tr("Failed") + " · " + frame["asset"]["name"])
        if state.selecting and not failed:
            chosen = i in state.selected
            tick = text("✓" if chosen else "")
            tick.setParent(btn)
            tick.setFixedSize(20, 20)
            tick.move(10, 10)
            tick.setAlignment(CENTER)
            tick.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            tick.setStyleSheet(f"background:{PAPER if chosen else INK};color:{INK};border:1px solid {PAPER};border-radius:5px")
        box.addWidget(btn)
        cap = row(gap=2)
        box.addLayout(cap)
        index = text(f"{i + 1:02}", f"font:12px Menlo;color:{SECONDARY}")
        index.setFixedHeight(30)
        cap.addWidget(index)
        self.actions = []
        if w.session.note_target(i) is not None:
            note = symbol("note", partial(w.note, i), compact=True)
            cap.addWidget(note)
            note.setProperty("tipLabel", tr("Edit note") if frame["note"] else tr("Add note"))
            note.setProperty("tipAction", "")
            if frame["note"]:
                note.setToolTip(frame["note"])
                note.setProperty("tipNote", frame["note"])
            else:
                self.actions.append(note)
        cap.addStretch()
        if failed:
            cap.addWidget(control("retry", partial(w.retry, i), compact=True))
        elif not state.selecting:
            for target in DECISIONS[status]:
                action, glyph = SYMBOLS[target]
                action_btn = symbol(action, partial(w.decide, target, i), glyph, True)
                self.actions.append(action_btn)
                cap.addWidget(action_btn)
            edit = symbol("edit", partial(w.edit, i), "arrow", True)
            self.actions.append(edit)
            cap.addWidget(edit)
        for action_btn in self.actions:
            action_btn.hide()
            action_btn.installEventFilter(self)
        btn.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.FocusIn:
            self.owner.tile_focused(self.index)
            self.refresh(True)
        elif event.type() == QEvent.Type.FocusOut:
            QTimer.singleShot(0, self.update_actions)
        return False

    def refresh(self, show):
        for btn in self.actions:
            btn.setVisible(show)

    def enterEvent(self, event):
        self.refresh(True)

    def update_actions(self):
        self.refresh(self.underMouse() or self.photo.hasFocus() or any(b.hasFocus() for b in self.actions))

    def leaveEvent(self, event):
        self.update_actions()


SCROLL_STYLE = """
            QScrollArea{border:0}
            QScrollBar:vertical{background:transparent;width:7px;margin:0}
            QScrollBar::handle:vertical{background:#57544e;border-radius:3px;min-height:28px}
            QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
            QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent}
        """


class SheetArea(QScrollArea):
    def __init__(self, window, visible):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet(SCROLL_STYLE)
        canvas = QWidget()
        self.setWidget(canvas)
        self.grid = QGridLayout(canvas)
        self.grid.setContentsMargins(32, 4, 32, 76)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.grid.setHorizontalSpacing(22)
        self.grid.setVerticalSpacing(15)
        self.tiles = {i: Tile(window, i) for i in visible}
        self.columns = 0
        self.reflow(window.width())

    def reflow(self, width):
        columns = 3 if width <= 985 else 5 if width >= 1720 else 4
        gap = self.grid.horizontalSpacing()
        tile_width = max(90, (width - 64 - gap * (columns - 1)) // columns)
        if columns != self.columns:
            for tile in self.tiles.values():
                self.grid.removeWidget(tile)
            for col in range(max(columns, self.columns)):
                self.grid.setColumnStretch(col, int(col < columns))
            for j, tile in enumerate(self.tiles.values()):
                self.grid.addWidget(tile, j // columns, j % columns)
            self.columns = columns
        for tile in self.tiles.values():
            tile.photo.setFixedHeight(tile_width * 2 // 3)
            tile.photo.setIconSize(QSize(tile_width - 6, tile_width * 2 // 3 - 6))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow(self.viewport().width())


def sheet(w):
    session = w.session
    state = session.state
    visible = session.visible()
    header(w)
    controls = QWidget()
    controls.setFixedHeight(78)
    bar = row(controls, 6)
    bar.setContentsMargins(32, 0, 32, 0)
    w.content.addWidget(controls)
    if state.selecting:
        all_selected = len(state.selected) == len(session.selectable())
        bar.addWidget(control("reset" if all_selected else "all", w.deselect if all_selected else w.select_all))
        count = tr("{count} selected", count=len(state.selected)) if state.selected else tr("Select frames")
        bar.addWidget(text(count, f"font:12px Menlo;color:{SECONDARY}"))
        bar.addStretch()
        marked = len(session.marked_selection())
        if marked:
            clear = control("clear" if marked == 1 else "clear_marks", w.clear_marks, glyph="erase")
            clear.setText(templates.icon_text(clear.text()))
            bar.addWidget(clear)
            bar.addWidget(separator(True))
        orient(bar, w, bool(state.selected))
        bar.addWidget(separator(True))
        done = control("done", w.clear_selection)
        done.setStyleSheet(done.styleSheet() + f"QPushButton:!hover{{background:{PANEL}}} QPushButton:!focus{{border-color:{EDGE}}}")
        bar.addWidget(done)
    else:
        for name, label in zip(FILTERS, (tr("All"), tr("Unreviewed"), tr("Keepers"), tr("Rejected")), strict=True):
            count = session.count(name)
            btn = control("filter", partial(w.filter_by, name), caption=f"{label}   {count}")
            btn.setToolTip(label)
            btn.setFixedHeight(34)
            btn.setCheckable(True)
            btn.setChecked(state.filter == name)
            btn.setStyleSheet(
                btn.styleSheet()
                + f"QPushButton{{color:{SECONDARY}}} QPushButton:checked{{background:#3a342c;border-color:#715f48;color:{PAPER}}}"
            )
            bar.addWidget(btn)
        bar.addStretch()
        if session.has_marks(visible):
            bar.addWidget(control("marks" if w.show_marks else "show", w.toggle_marks, glyph="eye"))
            bar.addWidget(separator(True))
        if session.selectable():
            bar.addWidget(control("select", w.begin_selection))
    if visible:
        w.sheet_area = SheetArea(w, visible)
        w.content.addWidget(w.sheet_area, 1)
    else:
        empty = {"Unreviewed": tr("Every frame has a mark."), "Keepers": tr("No keepers yet."), "Rejected": tr("No rejected frames.")}
        w.content.addStretch(2)
        w.content.addWidget(text(empty[state.filter], f"font:36px 'Newsreader';color:{PAPER}"), 0, CENTER)
        w.content.addSpacing(18)
        w.content.addWidget(control("rolls", partial(w.filter_by, "All"), caption=tr("Show All Frames")), 0, CENTER)
        w.content.addStretch(4)


def notice(window, message, actions):
    window.dismiss_notice()
    toast = QFrame(window)
    toast.setObjectName("reviewNotice")
    window.notice = toast
    toast.setStyleSheet(f"""
        QFrame#reviewNotice{{background:{PAPER};border-radius:21px}}
        QLabel{{background:transparent;color:{INK};font-weight:500}}
    """)
    content = row(toast, 6)
    content.setContentsMargins(16, 6, 12, 6)
    content.addWidget(text(message))
    for title, callback in actions:
        btn = templates.labeled_action("", title, title)
        btn.setStyleSheet(f"background:transparent;color:{INK};text-decoration:underline;padding:0 6px;font-size:13px")
        btn.setFixedHeight(30)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda checked=False, fn=callback: fn())
        content.addWidget(btn)
    toast.adjustSize()
    toast.move((window.width() - toast.width()) // 2, 16 if window.mode in ("Review", "Loupe") else window.height() - 68)
    toast.show()
    timer = QTimer(toast)
    timer.setSingleShot(True)
    timer.timeout.connect(toast.hide)
    timer.start(4700)
