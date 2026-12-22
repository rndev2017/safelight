"""A single movable scale for the selected print adjustment."""

from PyQt6.QtCore import QPointF, QRectF, QSignalBlocker, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QLinearGradient, QPen, QPolygonF
from PyQt6.QtWidgets import QApplication, QLineEdit, QSlider, QWidget

from negpy.desktop.view.widgets.segmented_choice import SegmentedChoice
from negpy.kernel.system.i18n import tr
from safelight_app.print_settings import PrintControls
from .widgets import CENTER, CHECKED, CLEAR, CLOSED, EDGE, GOLD, GRAB, HAND, PAPER, SECONDARY, clamp, font, painter

PITCH = 6


def signed(value):
    return f"{value:+g}".replace("-", "−") if value else "0"


class Scope(SegmentedChoice):
    def __init__(self, labels, hint, parent):
        super().__init__(tuple(("", label) for label in labels), hint, parent)
        self.setAccessibleName(hint)
        self.setFixedSize(self.sizeHint().width(), 29)
        self.setCursor(HAND)

    def _font(self, current):
        return font(12)

    def paintEvent(self, event):
        p = painter(self)
        p.setFont(self._font(False))
        for i, rect in enumerate(self._segments()):
            active = i == self.currentIndex()
            if active or self._hover == i:
                p.setPen(QColor(GOLD if self.hasFocus() else EDGE) if active else CLEAR)
                p.setBrush(QColor(CHECKED if active else "#333230"))
                p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 6, 6)
            p.setPen(QColor(PAPER if active else SECONDARY))
            p.drawText(rect, CENTER, self.choice_text(i))
            if self.is_edited(i):
                p.setPen(CLEAR)
                p.setBrush(QColor(GOLD))
                p.drawEllipse(QPointF(rect.center().x(), self.height() - 4), 1.5, 1.5)


class NumberEntry(QLineEdit):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFont(font(13, "Menlo"))
        self.setAlignment(CENTER)
        self.setStyleSheet(f"background:#141413;color:{PAPER};border:1px solid {GOLD};border-radius:4px;padding:0")
        self.editingFinished.connect(self.finish)
        self.hide()

    def begin(self, control):
        self.control = control
        self.setAccessibleName(control.accessibleName())
        self.setText(str(control.value()))
        self.setGeometry(control.number_rect().translated(QPointF(control.pos())).toRect())
        self.show()
        self.raise_()
        self.setFocus()
        self.selectAll()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.control.setFocus()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish()
            self.control.setFocus()
        else:
            super().keyPressEvent(event)

    def finish(self):
        if self.isHidden():
            return
        self.hide()
        try:
            value = int(self.text().replace("−", "-"))
        except ValueError:
            return
        self.control.setValue(clamp(value, self.control.minimum(), self.control.maximum()))


class Adjustment(QSlider):
    selected = pyqtSignal()
    edit_requested = pyqtSignal()
    reset_requested = pyqtSignal()

    def __init__(self, name, title, hint, bounds, parent):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setObjectName(name)
        self.setAccessibleName(title)
        self.setToolTip(hint)
        self.caption = self.title = title
        self.active = self.vertical = self.changed = False
        self.original = self.default = getattr(PrintControls(), name)
        self.setRange(*bounds)
        self.setCursor(HAND)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def load(self, value):
        self.original = value
        self.changed = abs(value - self.default) > 1e-8
        with QSignalBlocker(self):
            self.setValue(round(value))
        self.update()

    def number_rect(self):
        if self.vertical:
            return QRectF(4, self.height() / 2, self.width() - 8, 24)
        return QRectF(self.width() - 53, (self.height() - 24) / 2, 50, 24)

    def paintEvent(self, event):
        p = painter(self)
        if self.active or self.hasFocus() or self.underMouse():
            p.setPen(QColor(GOLD if self.hasFocus() else EDGE) if self.active or self.hasFocus() else CLEAR)
            p.setBrush(QColor(CHECKED if self.active else "#333230"))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        p.setPen(QColor(PAPER if self.active else SECONDARY))
        p.setFont(font(13))
        label = QRectF(10, 0, self.width() - 16, self.height() / 2) if self.vertical else QRectF(10, 0, self.width() - 62, self.height())
        align = Qt.AlignmentFlag.AlignLeft | (Qt.AlignmentFlag.AlignBottom if self.vertical else Qt.AlignmentFlag.AlignVCenter)
        p.drawText(label, align, self.caption)
        p.setPen(QColor(GOLD if self.active else SECONDARY))
        p.setFont(font(13, "Menlo"))
        align = Qt.AlignmentFlag.AlignLeft if self.vertical else Qt.AlignmentFlag.AlignRight
        p.drawText(self.number_rect().adjusted(6, 0, -6, 0), align | Qt.AlignmentFlag.AlignVCenter, signed(self.value()))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit()
            if self.number_rect().contains(event.position()):
                self.edit_requested.emit()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.reset_requested.emit()

    def wheelEvent(self, event):
        event.accept()


class Scale(QWidget):
    dial: Adjustment

    def __init__(self, parent):
        super().__init__(parent)
        self.vertical = False
        self.origin = None
        self.click = QTimer(self)
        self.click.timeout.connect(self.commit_click)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(GRAB)
        self.setToolTip(tr("Drag the scale to adjust the print."))

    def paintEvent(self, event):
        p = painter(self)
        v = self.vertical
        w, h = self.width(), self.height()
        dial = self.dial
        inset = 1 if self.hasFocus() else 0
        p.setPen(QPen(QColor(GOLD), 2) if inset else CLEAR)
        p.setBrush(QColor("#141413"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(inset, inset, -inset, -inset), 11, 11)
        edge = QLinearGradient(0, h if v else 0, 0 if v else w, 0)
        colors = {
            "warmth": ("#779dd5", "#f3a14d"),
            "tint": ("#89c873", "#d681c0"),
            "cyan": ("#d77967", "#75cbd0"),
            "color_intensity": ("#918b84", "#d681c0"),
        }.get(dial.objectName(), (PAPER, EDGE))
        edge.setColorAt(0, QColor(colors[0]))
        edge.setColorAt(0.5, QColor(PAPER if dial.objectName() in ("warmth", "tint", "cyan") else GOLD))
        edge.setColorAt(1, QColor(colors[1]))
        gap = 4 if inset else 0
        p.fillRect(QRectF(w - 3 - gap, 6, 2, h - 12) if v else QRectF(6, gap, w - 12, 2), edge)
        p.setFont(font(13, "Menlo"))
        half = (h if v else w) / 2
        radius = int(half / PITCH)
        lo, hi = dial.minimum(), dial.maximum()
        for n in range(max(lo, dial.value() - radius), min(hi, dial.value() + radius) + 1):
            end = n in (lo, hi)
            if not end and n % 2:
                continue
            delta = (n - dial.value()) * PITCH
            major = end or (n % 10 == 0 and n - lo > 6 and hi - n > 6)
            p.setOpacity(clamp((half - abs(delta) - 4) / 60, 0, 1))
            color = GOLD if end or n == 0 else PAPER if major else "#928e86"
            p.setPen(QPen(QColor(color), 2.5 if major else 1, cap=Qt.PenCapStyle.RoundCap))
            if v:
                y = h // 2 - delta
                p.drawLine(24, y, 39 if major else 31, y)
                if major:
                    p.drawText(QRectF(48, y - 11, w - 52, 22), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, signed(n))
            else:
                x = w // 2 + delta
                p.drawLine(x, h - 29, x, h - (46 if major else 38))
                if major:
                    p.drawText(QRectF(x - 24, 12, 48, 21), CENTER, signed(n))
        p.setOpacity(1)
        p.setPen(CLEAR)
        p.setBrush(QColor(GOLD))
        if v:
            p.translate(16, h / 2)
            p.rotate(90)
        else:
            p.translate(w / 2, h - 17)
        p.drawPolygon(QPolygonF([QPointF(0, 0), QPointF(-6, 9), QPointF(6, 9)]))

    def offset(self, event):
        return event.position().y() - self.height() / 2 if self.vertical else self.width() / 2 - event.position().x()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.commit_click()
            self.origin = self.offset(event)
            self.start_value = self.dial.value()
            self.position = float(self.start_value)
            self.setCursor(CLOSED)

    def mouseMoveEvent(self, event):
        if self.origin is None:
            return
        offset = self.offset(event)
        if not self.dial.isSliderDown() and abs(offset - self.origin) < 2:
            return
        self.dial.setSliderDown(True)
        flags = event.modifiers()
        speed = 0.2 if flags & Qt.KeyboardModifier.ShiftModifier else 5 if flags & Qt.KeyboardModifier.AltModifier else 1
        self.position = clamp(self.position + (offset - self.origin) * speed / PITCH, self.dial.minimum(), self.dial.maximum())
        self.origin = offset
        self.dial.setValue(round(self.position))

    def mouseReleaseEvent(self, event):
        if self.origin is None:
            return
        self.mouseMoveEvent(event)
        self.origin = None
        self.setCursor(GRAB)
        if self.dial.isSliderDown():
            self.dial.setSliderDown(False)
        else:
            # A double click resets the value without saving the first click as a version.
            self.dial.setSliderDown(True)
            self.dial.setValue(self.dial.value() - round(self.offset(event) / PITCH))
            self.click.start(QApplication.doubleClickInterval())

    def commit_click(self):
        if self.click.isActive():
            self.click.stop()
            self.dial.setSliderDown(False)

    def cancel_drag(self):
        if self.origin is not None:
            self.origin = None
            self.setCursor(GRAB)
            self.dial.setValue(self.start_value)
            self.dial.setSliderDown(False)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.click.stop()
            with QSignalBlocker(self.dial):
                self.dial.setSliderDown(False)
            self.dial.reset_requested.emit()

    def wheelEvent(self, event):
        self.commit_click()
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta and self.origin is None:
            step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            self.dial.setValue(self.dial.value() + (step if delta > 0 else -step))
        event.accept()
