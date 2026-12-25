"""Shared actions and layout helpers for Safelight views."""

from PyQt6.QtCore import QEvent, QRect, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFontDatabase, QFontMetrics, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QSizePolicy

from negpy.desktop.view.shortcut_registry import SAFELIGHT_ACTIONS, display_key, key_for, tooltip_with_shortcut
from negpy.desktop.view.styles import templates
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.elided_label import ElidedLabel
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.kernel.system.i18n import tr
from safelight_view import ART, INK, PAPER, RULE, SECONDARY

CENTER = Qt.AlignmentFlag.AlignCenter
EDGE = "#47443f"
FOCUS = "#cdb491"
IMPORT_ERROR = "#ffb4a4"
ACTION_HINTS = {
    "sheet": tr("Return to contact sheet"),
    "flip": tr("Flip horizontally"),
    "vertical": tr("Flip vertically"),
    "undo": tr("Undo decision"),
    "all": tr("Select all visible frames"),
}


class VersionCombo(StepCombo):
    def _step_target(self, step: int) -> int:
        target = self.currentIndex() + step
        return target if 0 <= target < self.count() else -1


def version_selector(history):
    labels = [f"V{j}   {v['name']}" for j, v in enumerate(history)]
    box = VersionCombo.of(labels, tr("Choose a saved print."))
    box.setFixedHeight(38)
    box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return box


class RollTitle(ElidedLabel):
    def __init__(self, title, header):
        super().__init__(title, header)
        self.expanded = False
        self.base_height = header.height()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setAccessibleName(title)
        self.setAccessibleDescription(description("roll_title"))
        self.setStyleSheet(f"""
            QLabel {{font:31px 'Newsreader'; color:{PAPER}; padding-top:5px}}
            QLabel:focus {{border-bottom:1px solid {FOCUS}}}
        """)

    def reflow(self):
        clipped = self.is_elided()
        self.expanded = self.expanded and clipped
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if clipped else Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor if clipped else Qt.CursorShape.ArrowCursor)
        self.setToolTip(self.text() if clipped and not self.expanded else "")
        height = self.base_height
        if self.expanded:
            self.wrap_flags = int(Qt.AlignmentFlag.AlignVCenter) | int(Qt.TextFlag.TextWordWrap)
            bounds = self.fontMetrics().boundingRect(self.contentsRect(), self.wrap_flags, self.text())
            if bounds.width() > self.contentsRect().width():
                self.wrap_flags |= int(Qt.TextFlag.TextWrapAnywhere)
                bounds = self.fontMetrics().boundingRect(self.contentsRect(), self.wrap_flags, self.text())
            height = max(height, bounds.height() + 24)
        self.parentWidget().setFixedHeight(height)
        self.update()

    def paintEvent(self, event):
        if self.expanded:
            QPainter(self).drawText(self.contentsRect(), self.wrap_flags, self.text())
        else:
            super().paintEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.reflow()

    def toggle(self):
        self.expanded = not self.expanded
        self.reflow()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.toggle()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.toggle()
        else:
            super().keyPressEvent(event)


class SwitchFocus(QFrame):
    def __init__(self, button):
        super().__init__(button)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(0, 1, 39, 28)
        self.setStyleSheet("background:transparent;border:2px solid #e6c698;border-radius:14px")
        self.hide()
        button.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.FocusIn:
            self.setVisible(event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason))
        elif event.type() in (QEvent.Type.FocusOut, QEvent.Type.MouseButtonPress):
            self.hide()
        return False


def roll_switch(label, checked, tooltip):
    switch = templates.labeled_toggle("", label, checked, tooltip)
    switch.setFixedHeight(30)
    switch.setIconSize(QSize(34, 18))
    switch.setCursor(Qt.CursorShape.PointingHandCursor)
    switch.setStyleSheet(f"""
        QPushButton, QPushButton:hover, QPushButton:focus {{background:transparent; color:{PAPER}; text-align:left;
            text-decoration:none; padding:0 0 0 5px; border:0; font-size:{THEME.font_size_base}px}}
    """)
    icon = QIcon()
    for active, state in ((True, QIcon.State.On), (False, QIcon.State.Off)):
        pixmap = QPixmap(68, 36)
        pixmap.setDevicePixelRatio(2)
        pixmap.fill(Qt.GlobalColor.transparent)
        with QPainter(pixmap) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(PAPER if active else "#777571"))
            p.drawRoundedRect(QRectF(0, 0, 29, 18), 9, 9)
            p.setBrush(QColor("#222222"))
            p.drawEllipse(QRectF(14 if active else 3, 3, 12, 12))
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active):
            icon.addPixmap(pixmap, mode, state)
    switch.setIcon(icon)
    SwitchFocus(switch)
    return switch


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


def action_tip(widget, label, action):
    widget.setProperty("tipLabel", label)
    widget.setProperty("tipAction", action)
    widget.setToolTip(tooltip_with_shortcut(label, "safelight_" + action))


def control(action, callback, *, glyph="", caption=None, primary=False, compact=False):
    label = description(action) if caption is None else caption
    hint = ACTION_HINTS.get(action, description(action))
    binding = "escape" if action == "sheet" else action
    btn = templates.labeled_action("", label, hint)
    btn.setObjectName(action)
    action_tip(btn, hint, binding)
    btn.setAccessibleName(label or description(action))
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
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


def paint_popup(painter, rect, *, surface="#2c2b29", edge="#4b4945", radius=12):
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
    painter.fillRect(rect, Qt.GlobalColor.transparent)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(surface))
    painter.setPen(QColor(edge))
    painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)


class ReviewMenu(QMenu):
    def __init__(self, window):
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setStyleSheet("""
            QMenu {background:transparent; border:1px solid transparent; padding:5px}
            QMenu::item {height:36px; padding:0 11px}
            QMenu::separator {height:11px}
        """)
        self.setMinimumWidth(236)
        self.caption = None

    def set_caption(self, title):
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPixelSize(THEME.font_size_small)
        self.caption = self.addAction(QFontMetrics(font).elidedText(title, Qt.TextElideMode.ElideMiddle, self.minimumWidth() - 34))
        assert self.caption is not None
        self.caption.setFont(font)
        self.caption.setEnabled(False)

    def item(self, action, glyph, callback, *, caption=None):
        entry = self.addAction(icon(glyph) if isinstance(glyph, str) else glyph, caption or description(action))
        hint = display_key(key(action))
        assert entry is not None
        entry.setData(hint)
        entry.triggered.connect(lambda: callback())
        width = self.fontMetrics().horizontalAdvance(entry.text() + hint)
        self.setMinimumWidth(max(self.minimumWidth(), 45 + width + 32))

    def event(self, event):
        if event.type() != QEvent.Type.KeyPress or not self.actions():
            return super().event(event)
        pressed = event.key()
        items = [entry for entry in self.actions() if entry.isVisible() and entry.isEnabled() and not entry.isSeparator()]
        if not items:
            return super().event(event)
        if pressed == Qt.Key.Key_Home:
            target = items[0]
        elif pressed == Qt.Key.Key_End:
            target = items[-1]
        elif pressed in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Down, Qt.Key.Key_Up):
            if pressed in (Qt.Key.Key_Up, Qt.Key.Key_Backtab) or event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                items.reverse()
            current = self.activeAction()
            target = items[(items.index(current) + 1) % len(items)] if current in items else items[0]
        else:
            return super().event(event)
        self.setActiveAction(target)
        return True

    def paintEvent(self, event):
        # Use the native hit areas for both pointer and keyboard selection.
        with QPainter(self) as painter:
            paint_popup(painter, self.rect())
            for entry in self.actions():
                rect = self.actionGeometry(entry)
                if entry.isSeparator():
                    painter.setPen(QColor("#4b4945"))
                    painter.drawLine(rect.left() + 8, rect.center().y(), rect.right() - 8, rect.center().y())
                    continue
                if entry == self.caption:
                    painter.save()
                    painter.setPen(QColor(FOCUS))
                    painter.setFont(entry.font())
                    painter.drawText(rect.adjusted(11, 0, -11, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, entry.text())
                    painter.restore()
                    continue
                if entry == self.activeAction():
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor("#50473b"))
                    painter.drawRoundedRect(rect, 7, 7)
                line = rect.adjusted(11, 0, -11, 0)
                if not entry.icon().isNull():
                    entry.icon().paint(painter, QRect(line.x(), line.y() + (line.height() - 18) // 2, 18, 18))
                    line.adjust(28, 0, 0, 0)
                painter.setPen(QColor(PAPER))
                painter.drawText(line, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, entry.text())
                if entry.data():
                    painter.setPen(QColor(SECONDARY))
                    painter.drawText(line, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, entry.data())
