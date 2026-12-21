"""Safelight window capture, freehand markup and local reports."""

import json
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QVBoxLayout, QWidget

from negpy.desktop.view.keyboard_shortcuts import bind_safelight_actions
from negpy.desktop.view.styles import templates
from negpy.desktop.view.widgets.dialog_geometry import remember_dialog_geometry
from negpy.kernel.system.i18n import tr
from safelight_view import ANNOTATION, FEEDBACK_INSET, INK, PAPER, paper_button


def save_report(root: Path, image: QImage, description: str, view: str, frame: int | None) -> Path:
    """The Safelight library lock permits one writer. Publish the PNG before its reference."""
    index = root / "feedback.json"
    reports = json.loads(index.read_text(encoding="utf-8")) if index.exists() else []
    if not isinstance(reports, list):
        raise ValueError(index)
    key = uuid4().hex
    screenshot = root / "feedback" / f"{key}.png"
    screenshot.parent.mkdir(exist_ok=True)
    reports.append(
        dict(
            id=key,
            created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            view=view,
            frame=frame,
            description=description,
            screenshot=screenshot.relative_to(root).as_posix(),
        )
    )
    try:
        if not image.save(str(screenshot)):
            raise OSError(screenshot)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete_on_close=False) as temp:
            json.dump(reports, temp, indent=2, ensure_ascii=False)
            temp.write("\n")
            temp.close()
            Path(temp.name).replace(index)
    except (OSError, ValueError):
        screenshot.unlink(missing_ok=True)
        raise
    return index


def show_feedback_toast(window: QWidget) -> None:
    toast = window.findChild(QLabel, "feedbackToast", Qt.FindChildOption.FindDirectChildrenOnly)
    if toast is None:
        toast = QLabel(tr("Saved feedback"), window)
        toast.setObjectName("feedbackToast")
        toast.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        toast.setStyleSheet(f"background:{PAPER};color:{INK};padding:8px 16px;border-radius:16px;font-weight:500")
        timer = QTimer(toast)
        timer.setSingleShot(True)
        timer.timeout.connect(toast.hide)
    else:
        timer = toast.findChild(QTimer)
    toast.adjustSize()
    toast.move((window.width() - toast.width()) // 2, window.height() - toast.height() - FEEDBACK_INSET)
    toast.show()
    toast.raise_()
    timer.start(2000)


class Markup(QWidget):
    changed = pyqtSignal()

    def __init__(self, shot: QImage):
        super().__init__()
        self.shot = shot
        self.strokes: list[QPolygonF] = []
        self.drawing = False
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip(tr("Draw on the screenshot to point out the problem."))
        self.setMinimumSize(320, 160)

    def target(self):
        size = self.shot.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2, size.width(), size.height())

    def point(self, event):
        box = self.target()
        pos = event.position()
        return QPointF((pos.x() - box.x()) / box.width(), (pos.y() - box.y()) / box.height())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.target().contains(event.position()):
            self.drawing = True
            self.strokes.append(QPolygonF([self.point(event)]))
            self.changed.emit()
            self.update()

    def mouseMoveEvent(self, event):
        if self.drawing:
            self.strokes[-1].append(self.point(event))
            self.update()

    def mouseReleaseEvent(self, event):
        if self.drawing and event.button() == Qt.MouseButton.LeftButton:
            self.mouseMoveEvent(event)
            self.drawing = False

    def undo(self):
        self.drawing = False
        if self.strokes:
            self.strokes.pop()
            self.changed.emit()
            self.update()

    def paint_marks(self, painter, box):
        painter.setClipRect(box)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for stroke in self.strokes:
            line = QPolygonF([QPointF(box.x() + p.x() * box.width(), box.y() + p.y() * box.height()) for p in stroke])
            pen = QPen(QColor(ANNOTATION), max(2.0, box.width() / 240))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            if line.first() == line.last() and line.boundingRect().isNull():
                painter.drawPoint(line.first())
            else:
                painter.drawPolyline(line)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            box = self.target()
            painter.drawImage(box, self.shot)
            self.paint_marks(painter, box)

    def annotated(self):
        # The preview uses logical points. Keep the captured Retina pixels on disk.
        image = self.shot.copy()
        image.setDevicePixelRatio(1)
        with QPainter(image) as painter:
            self.paint_marks(painter, QRectF(image.rect()))
        return image


class FeedbackDialog(QDialog):
    def __init__(self, parent, shot, root, view, frame, *, repo=None):
        super().__init__(parent)
        self.root, self.view, self.frame = root, view, frame
        self.setWindowTitle(tr("Feedback"))
        self.resize(860, 640)
        body = QVBoxLayout(self)
        bar = QHBoxLayout()
        body.addLayout(bar)
        title = QLabel(tr("Feedback"))
        title.setObjectName("brand")
        title.setIndent(0)
        bar.addWidget(title, 1)
        self.canvas = Markup(shot)
        self.undo = templates.labeled_action("", tr("Undo Mark"), "")
        bar.addWidget(self.undo)
        body.addWidget(templates.hint_label(self.canvas.toolTip()))
        body.addWidget(self.canvas, 1)
        self.note = QPlainTextEdit()
        self.note.setPlaceholderText(tr("What went wrong?"))
        self.note.setToolTip(self.note.placeholderText())
        self.note.setMaximumHeight(self.note.fontMetrics().lineSpacing() * 5)
        body.addWidget(self.note)
        footer = QHBoxLayout()
        body.addLayout(footer)
        footer.addWidget(templates.hint_label(tr("Reports stay on this Mac in feedback.json.")), 1)
        cancel = templates.labeled_action("", tr("Cancel"), tr("Discard this report."))
        self.save = paper_button(tr("Save"), "", height=38)
        footer.addWidget(cancel)
        footer.addWidget(self.save)
        templates.pin_dialog_default(self.save, scope=self)
        cancel.clicked.connect(self.reject)
        bind_safelight_actions({"safelight_undo_mark": (self.undo, self.canvas.undo), "safelight_save_feedback": (self.save, self.accept)})
        self.note.textChanged.connect(self.sync)
        self.canvas.changed.connect(self.sync)
        self.sync()
        self.note.setFocus()
        remember_dialog_geometry(self, repo, "safelight_feedback")

    def sync(self):
        self.undo.setEnabled(bool(self.canvas.strokes))
        self.save.setEnabled(bool(self.canvas.strokes or self.note.toPlainText().strip()))

    def accept(self):
        try:
            save_report(self.root, self.canvas.annotated(), self.note.toPlainText().strip(), self.view, self.frame)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self, tr("Feedback"), tr("Could not save the report. Check {path} and try again.", path=str(self.root)) + "\n" + str(exc)
            )
            return
        super().accept()
