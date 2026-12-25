"""Import progress for the Archive and the current roll."""

import qtawesome as qta
from PyQt6.QtCore import QFileSystemWatcher, QObject, QPoint, QRectF, QSize, Qt, pyqtSlot
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QFrame, QProgressBar, QVBoxLayout, QHBoxLayout, QLabel

from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.styles.templates import icon_text
from negpy.kernel.system.i18n import tr
from negpy.kernel.system.text import count_of
from safelight_view import PAPER, SECONDARY
from .controls import EDGE, FOCUS, IMPORT_ERROR, control, icon, paint_popup, text
from .imports import ImportQueue


def failed_count(count):
    return count_of(count, "failed scan")


def import_phase(state):
    if not state.done:
        return tr("Checking scans")
    return tr("Making previews") if state.previews else tr("Making proofs")


def finishing_count(done, total):
    return tr("Finishing proofs") + " · " + tr("{done} of {total}", done=done, total=total)


def proof_summary(state):
    ready = tr("Previews ready") if state.previews else count_of(state.proofs, "proof ready", "proofs ready")
    return ready + " · " + failed_count(state.failed) if state.failed else ready


def failure_hint(folder, reason):
    if reason == "storage":
        return text(tr("Could not save the roll. Check disk space and permissions, then retry."))
    if reason != "folder":
        return text(tr("Could not read the scans. Check the files and retry."))
    hint = text("")
    _FolderWatcher(hint, folder)
    return hint


class _FolderWatcher(QObject):
    def __init__(self, hint, folder):
        super().__init__(hint)
        self.folder = folder
        self.watcher = QFileSystemWatcher(self)
        self.refresh()

    @pyqtSlot()
    def refresh(self):
        folder = self.folder
        available = folder.is_dir()
        hint = self.parent()
        if available:
            hint.setText(tr("The folder is available. Retry the import."))
        else:
            hint.setText(tr("The folder is unavailable. Reconnect the drive and retry."))
        for directory in folder.parents:
            if not directory.is_dir():
                continue
            path = str(directory)
            if path in self.watcher.directories():
                return
            # A disconnected drive can leave a stale path in the native watcher.
            watcher = QFileSystemWatcher(self)
            if watcher.addPath(path):
                watcher.directoryChanged.connect(self.refresh)
                self.watcher.deleteLater()
                self.watcher = watcher
                return
            watcher.deleteLater()


def failure_cover(width, retry):
    cover = QFrame()
    cover.setFixedSize(width, 199)
    cover.setStyleSheet("QFrame#missingProof {background:#252524;border-radius:8px}")
    cover.setObjectName("missingProof")
    layout = QVBoxLayout(cover)
    layout.setContentsMargins(8, 8, 8, 8)
    layout.setSpacing(0)
    strip = QFrame()
    strip.setObjectName("failureStrip")
    strip.setStyleSheet(f"QFrame#failureStrip {{background:rgba(18,18,18,200);border:1px solid {EDGE};border-radius:7px}}")
    row = QHBoxLayout(strip)
    row.setContentsMargins(12, 3, 5, 3)
    warning = QLabel()
    warning.setStyleSheet("background:transparent")
    warning.setPixmap(qta.icon("mdi6.alert-outline", color=IMPORT_ERROR).pixmap(19, 19))
    row.addWidget(warning)
    message = text(tr("Import failed"), f"background:transparent;color:{IMPORT_ERROR}")
    message.setWordWrap(True)
    row.addWidget(message, 1)
    button = control("retry_import", retry, caption=tr("Retry"))
    button.setStyleSheet(button.styleSheet() + f"QPushButton {{color:{IMPORT_ERROR}}}")
    row.addWidget(button)
    layout.addWidget(strip)
    image = QLabel()
    image.setStyleSheet("background:transparent")
    image.setPixmap(qta.icon("mdi6.image-outline", color=THEME.text_hint).pixmap(42, 42))
    layout.addWidget(image, 1, Qt.AlignmentFlag.AlignCenter)
    layout.addSpacing(strip.sizeHint().height())
    return cover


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
            detail = import_phase(state) + (" · " + counts if state.done else "")
            if state.failed:
                detail += " · " + failed_count(state.failed)
            glyph = progress_icon(state.done, state.total)
        elif not queue.last_key:
            caption = detail = tr("Import failed")
            glyph = icon("x")
        elif state.failed:
            caption = failed_count(state.failed)
            detail = proof_summary(state)
            glyph = icon("x")
        else:
            caption = tr("Previews ready") if state.previews else tr("Import complete")
            detail = proof_summary(state)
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


class ProofStatus(QFrame):
    """Progress for the open roll. Publishing a proof never replaces the visible photo."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.failed_index = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        group = QVBoxLayout()
        self.caption = text("")
        self.meter = proof_meter()
        self.meter.setFixedHeight(4)
        group.addWidget(self.caption)
        group.addWidget(self.meter)
        layout.addLayout(group)
        self.retry = control("retry", self._retry, caption=tr("Retry"), compact=True)
        layout.addWidget(self.retry)
        self.refresh()

    def _retry(self):
        if self.failed_index is not None:
            self.window.retry(self.failed_index)

    def refresh(self):
        window = self.window
        session = window.session
        key = session.roll["key"]
        pending = [i for i, frame in enumerate(session.frames) if "preview_sha256" in frame]
        self.failed_index = next(
            (
                i
                for i in pending
                if (key, i) not in window.retries and (session.frames[i].get("proof_failed") or (key, i) in window.retry_errors)
            ),
            None,
        )
        total = len(session.frames) - session.count("Failed")
        done = total - len(pending)
        self.retry.setVisible(self.failed_index is not None)
        self.meter.setVisible(bool(pending))
        self.meter.setRange(0, total)
        self.meter.setValue(done)
        if self.failed_index is not None:
            self.caption.setText(tr("Proof failed for frame {number}", number=f"{self.failed_index + 1:02}"))
            self.caption.setToolTip(tr("You can still review the preview."))
        else:
            self.caption.setToolTip("")
            self.caption.setText(finishing_count(done, total) if pending else tr("Proofs ready"))
