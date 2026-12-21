"""Safelight window capture, freehand markup and local reports."""

import json
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPixmap, QColor, QImage, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from negpy.desktop.view.keyboard_shortcuts import bind_safelight_actions
from negpy.desktop.view.styles import templates
from negpy.desktop.view.widgets.dialog_geometry import remember_dialog_geometry
from negpy.kernel.system.i18n import tr
from safelight_view import RULE, ANNOTATION, FEEDBACK_INSET, INK, PAPER, SECONDARY, paper_button


def load_reports(root: Path) -> list[dict]:
    index = root / "feedback.json"
    reports = json.loads(index.read_text(encoding="utf-8")) if index.exists() else []
    if not isinstance(reports, list) or any(not isinstance(row, dict) for row in reports):
        raise ValueError(index)
    return reports


def report_image(root: Path, report: dict) -> QImage:
    key = report.get("id")
    if not isinstance(key, str) or len(key) != 32 or any(c not in "0123456789abcdef" for c in key):
        return QImage()
    path = root / "feedback" / f"{key}.png"
    if path.is_symlink() or path.parent.is_symlink() or report.get("screenshot") != path.relative_to(root).as_posix():
        return QImage()
    return QImage(str(path), "PNG")


def save_report(root: Path, image: QImage, description: str, view: str, frame: int | None) -> Path:
    """The Safelight library lock permits one writer. Publish the PNG before its reference."""
    index = root / "feedback.json"
    reports = load_reports(root)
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


def show_toast(window: QWidget, message: str) -> None:
    toast = window.findChild(QLabel, "feedbackToast", Qt.FindChildOption.FindDirectChildrenOnly)
    if toast is None:
        toast = QLabel(window)
        toast.setTextFormat(Qt.TextFormat.PlainText)
        toast.setObjectName("feedbackToast")
        toast.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        toast.setStyleSheet(f"background:{PAPER};color:{INK};padding:8px 16px;border-radius:16px;font-weight:500")
        timer = QTimer(toast)
        timer.setSingleShot(True)
        timer.timeout.connect(toast.hide)
    else:
        timer = toast.findChild(QTimer)
    toast.setText(message)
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
        body.setContentsMargins(26, FEEDBACK_INSET, 26, 24)
        body.setSpacing(0)
        bar = QHBoxLayout()
        body.addLayout(bar)
        title = QLabel(tr("Feedback"))
        title.setObjectName("brand")
        title.setIndent(0)
        title.setStyleSheet("font-size:32px")
        bar.addWidget(title, 1)
        self.canvas = Markup(shot)
        self.undo = templates.labeled_action("", tr("Undo Mark"), "")
        bar.addWidget(self.undo)
        body.addSpacing(4)
        body.addWidget(templates.hint_label(self.canvas.toolTip()))
        body.addSpacing(14)
        body.addWidget(self.canvas, 1)
        body.addSpacing(16)
        self.note = QPlainTextEdit()
        self.note.setPlaceholderText(tr("What went wrong?"))
        self.note.setToolTip(self.note.placeholderText())
        self.note.setStyleSheet("QPlainTextEdit {padding:12px 14px; border-radius:6px}")
        self.note.setMaximumHeight(max(86, self.note.fontMetrics().lineSpacing() * 5))
        body.addWidget(self.note)
        body.addSpacing(FEEDBACK_INSET)
        footer = QHBoxLayout()
        footer.setSpacing(10)
        body.addLayout(footer)
        privacy = templates.hint_label(tr("Reports saved locally"))
        privacy.setStyleSheet(f"color:{SECONDARY};font-size:13px")
        footer.addWidget(privacy, 1)
        cancel = templates.labeled_action("", tr("Cancel"), tr("Discard this report."))
        self.save = paper_button(tr("Save"), "", height=38)
        self.save.setMinimumWidth(80)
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


class FeedbackHistory(QDialog):
    def __init__(self, parent, root, reports, *, repo=None):
        super().__init__(parent)
        self.root = root
        self.setWindowTitle(tr("Feedback"))
        self.resize(900, 620)
        body = QVBoxLayout(self)
        body.setContentsMargins(24, 20, 24, 20)
        self.title = QLabel()
        self.title.setObjectName("title")
        self.title.setIndent(0)
        header = QHBoxLayout()
        header.addWidget(self.title, 1)
        new = templates.labeled_action("", tr("New Feedback…"), tr("Report a problem with a screenshot of this window."))
        new.clicked.connect(parent.report)
        header.addWidget(new)
        body.addLayout(header)
        row = QHBoxLayout()
        body.addLayout(row, 1)
        self.entries = QListWidget()
        self.entries.setToolTip(tr("View all feedback on this Mac."))
        self.entries.setWordWrap(True)
        self.entries.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.entries.setStyleSheet(
            f"QListWidget {{border:0}} QListWidget::item {{padding:12px}} QListWidget::item:selected {{background:{RULE};color:{PAPER};border-radius:6px}}"
        )
        self.entries.currentRowChanged.connect(self.select)
        row.addWidget(self.entries, 1)
        detail = QVBoxLayout()
        row.addLayout(detail, 2)
        self.note = QPlainTextEdit()
        self.note.setReadOnly(True)
        self.note.setMaximumHeight(112)
        detail.addWidget(self.note)
        self.photo = QLabel()
        self.photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        detail.addWidget(self.photo, 1)
        self.original = QPixmap()
        footer = QHBoxLayout()
        footer.addStretch()
        close = paper_button(tr("Close"), tr("Close"), height=38)
        close.clicked.connect(self.accept)
        footer.addWidget(close)
        body.addLayout(footer)
        templates.pin_dialog_default(close, scope=self)
        self.populate(reports)
        remember_dialog_geometry(self, repo, "safelight_history")

    def refresh(self):
        try:
            self.populate(load_reports(self.root))
        except (OSError, ValueError):
            QMessageBox.warning(self, tr("Feedback"), tr("Could not read feedback.json."))

    def populate(self, reports):
        self.title.setText(tr("Feedback") + f" ({len(reports)})")
        self.entries.clear()
        self.reports = reports[::-1]
        for row in self.reports:
            stamp = str(row.get("created_at", ""))[:16].replace("T", " ")
            view = str(row.get("view", ""))
            if row.get("frame") is not None:
                view += f" · {row['frame']}"
            text = str(row.get("description", "")).strip() or tr("Screenshot")
            item = QListWidgetItem(stamp + "  ·  " + view + "\n" + " ".join(text.split())[:68])
            self.entries.addItem(item)
        self.entries.setVisible(bool(reports))
        self.note.setVisible(bool(reports))
        if reports:
            self.entries.setCurrentRow(0)
        else:
            self.photo.setText(tr("No saved feedback"))

    def select(self, index):
        if index < 0:
            return
        report = self.reports[index]
        self.note.setPlainText(str(report.get("description", "")))
        self.original = QPixmap.fromImage(report_image(self.root, report))
        if self.original.isNull():
            self.photo.setText(tr("Screenshot unavailable"))
        else:
            self.scale_photo()

    def scale_photo(self):
        if not self.original.isNull():
            self.photo.setPixmap(
                self.original.scaled(self.photo.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scale_photo()
