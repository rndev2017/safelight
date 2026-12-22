"""Import progress for the Archive and the current roll."""

from PyQt6.QtCore import QPoint, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QFrame, QProgressBar, QVBoxLayout

from negpy.desktop.view.styles.templates import icon_text
from negpy.kernel.system.i18n import tr
from safelight_view import PAPER, SECONDARY
from .controls import EDGE, FOCUS, control, icon, paint_popup, text
from .imports import ImportQueue


def proof_meter():
    meter = QProgressBar()
    meter.setTextVisible(False)
    meter.setStyleSheet(f"QProgressBar::chunk {{background:{PAPER}}}")
    return meter


def progress_icon(done, total):
    image = QPixmap(38, 38)
    image.setDevicePixelRatio(2)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ring = QRectF(1.5, 1.5, 16, 16)
        painter.setPen(QPen(QColor(EDGE), 2))
        painter.drawEllipse(ring)
        painter.setPen(QPen(QColor(PAPER), 2))
        painter.drawArc(ring, 90 * 16, -round(360 * 16 * done / max(total, 1)))
    return QIcon(image)


class ImportStatus(QFrame):
    def __init__(self, queue: ImportQueue, open_roll, can_open):
        button = control("import_progress", self.show_panel)
        super().__init__(button, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.button = button
        self.queue = queue
        self.can_open = can_open
        button.setIconSize(QSize(19, 19))
        font = button.font()
        font.setFeature(QFont.Tag.fromString("tnum"), 1)
        button.setFont(font)
        button.setStyleSheet(button.styleSheet() + f"QPushButton {{border-color:{EDGE}}} QPushButton:focus {{border-color:{FOCUS}}}")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(340)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        self.title = text("", f"background:transparent;color:{PAPER};font:26px Newsreader")
        self.detail = text("", f"background:transparent;color:{SECONDARY};font:12px Menlo")
        self.meter = proof_meter()
        self.hint = text(tr("Open this roll when you are ready."), f"background:transparent;color:{SECONDARY}")
        self.open_button = control("open_import", open_roll, primary=True)
        for item in (self.title, self.detail, self.hint):
            item.setWordWrap(True)
        for item in (self.title, self.detail, self.meter, self.hint):
            layout.addWidget(item)
        layout.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.refresh()

    def refresh(self):
        queue = self.queue
        state = queue.progress
        current = bool(queue.pending)
        title = queue.pending[0].metadata["title"] if current else queue.last_title
        self.title.setText(self.title.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, self.width() - 40))
        self.title.setToolTip(title)
        self.title.setAccessibleName(title)
        counts = tr("{done} of {total}", done=state.done, total=state.total)
        if current:
            caption = tr("Importing · {count}", count=counts)
            detail = tr("Making proofs · {count}", count=counts) if state.done else tr("Checking scans")
            glyph = progress_icon(state.done, state.total)
        elif not queue.last_key:
            caption = detail = tr("Import failed")
            glyph = icon("x")
        elif state.failed:
            caption = tr("Retry") + f" · {state.failed}"
            detail = tr("Proofs {proofs} · Retry {failed}", proofs=state.proofs, failed=state.failed)
            glyph = icon("x")
        else:
            caption = tr("Import complete")
            detail = tr("Proofs ready · {count}", count=counts)
            glyph = icon("check")
        self.button.setText(icon_text(caption + " ▾"))
        self.button.setAccessibleName(caption)
        self.button.setIcon(glyph)
        self.detail.setText(detail)
        self.meter.setRange(0, state.total)
        self.meter.setValue(state.done)
        self.meter.setVisible(current or bool(queue.last_key))
        self.hint.setVisible(bool(queue.last_key))
        self.open_button.setVisible(bool(queue.last_key))
        self.open_button.setEnabled(self.can_open())
        if self.isVisible():
            self.adjustSize()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            paint_popup(painter, self.rect(), surface="#282827", edge="#44413e", radius=10)

    def show_panel(self):
        self.refresh()
        self.adjustSize()
        anchor = self.button.mapToGlobal(QPoint(self.button.width(), self.button.height() + 6))
        area = self.button.screen().availableGeometry()
        self.show()
        self.move(max(area.left(), anchor.x() - self.width()), min(anchor.y(), area.bottom() - self.height()))
        target = self.open_button if self.open_button.isVisible() and self.open_button.isEnabled() else self
        target.setFocus(Qt.FocusReason.PopupFocusReason)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.button.setFocus(Qt.FocusReason.PopupFocusReason)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.open_button.isVisible():
            self.open_button.click()
        else:
            super().keyPressEvent(event)
