"""Rotation controls for the Darkroom crop tool."""

from functools import partial
from math import isfinite

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPen, QPolygonF
from PyQt6.QtWidgets import QBoxLayout, QLineEdit, QWidget

from negpy.features.geometry.logic import rotation_drag_angle, straighten_delta_degrees
from negpy.features.geometry.models import FINE_ROTATION_LIMIT
from negpy.kernel.system.i18n import tr
from safelight_app.controls import action_tip
from safelight_app.orientation import OrientationAction
from .scale import PITCH, signed
from .widgets import CENTER, CLEAR, CLOSED, GOLD, GRAB, PAPER, SECONDARY, button, clamp, font, label, painter, panel, row, rule


def angle_value(value):
    return round(clamp(value, -FINE_ROTATION_LIMIT, FINE_ROTATION_LIMIT), 2) or 0.0


class RotationPanel:
    def __init__(self, view):
        self.view = view
        self.panel = panel(view)
        self.layout = row(self.panel, 12, 7)
        controls = row(gap=5)
        self.layout.addLayout(controls)
        self.back = button("crop_back", tr("Crop"), view.close_rotation, "back", text=True)
        action_tip(self.back, tr("Back to Crop"), "crop_back")
        controls.addWidget(self.back)
        self.left_rule, self.right_rule = rule(), rule()
        controls.addWidget(self.left_rule)
        for action, name, title in (
            (OrientationAction.ROTATE_LEFT, "left", tr("Turn left 90°")),
            (OrientationAction.ROTATE_RIGHT, "right", tr("Turn right 90°")),
            (OrientationAction.FLIP_HORIZONTAL, "flip", tr("Flip horizontally")),
            (OrientationAction.FLIP_VERTICAL, "vertical", tr("Flip vertically")),
        ):
            controls.addWidget(button(name, title, partial(view.turn, action), name, size=35))
        controls.addWidget(self.right_rule)
        self.level = button("crop_level", tr("Level"), view.toggle_level, "level", text=True, check=True)
        action_tip(self.level, tr("Draw a line to straighten the picture."), "crop_level")
        controls.addWidget(self.level)
        self.zero = button("crop_zero", tr("Reset rotation and flips"), view.reset_rotation, "reset")
        controls.addWidget(self.zero)
        fine = row(gap=3)
        self.layout.addLayout(fine)
        self.scale = AngleScale(view, self.panel)
        self.entry = AngleEntry(view, self.panel)
        fine.addWidget(self.scale)
        fine.addWidget(self.entry)
        fine.addWidget(label("°", f"color:{GOLD};font-size:15px"))
        self.hint = label(
            tr("Draw along the horizon or a vertical edge."), "background:#2b2a28;border-radius:10px;padding:7px 13px;font-size:13px", view
        )
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hint.adjustSize()
        self.hint.hide()
        self.panel.hide()
        self.drag = self.end = None

    def arrange(self):
        width = self.view.width()
        compact = width < 760
        stacked = width < 600
        self.layout.setDirection(QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight)
        self.layout.setContentsMargins(8 if compact else 12, 6, 8 if compact else 12, 6)
        self.left_rule.setVisible(not compact)
        self.right_rule.setVisible(not compact)
        self.level.setText("" if compact else tr("Level"))
        self.scale.setFixedWidth(246 if stacked else 148 if compact else round(clamp(width * 0.24, 136, 334)))
        self.panel.setFixedHeight(108 if stacked else 68)
        self.layout.activate()
        self.panel.resize(self.panel.sizeHint().width(), self.panel.height())
        self.panel.move((width - self.panel.width()) // 2, self.view.height() - self.panel.height() - 20)
        self.hint.move((width - self.hint.width()) // 2, 12)

    def sync(self):
        if not self.entry.hasFocus():
            self.entry.setText(f"{self.view.angle_degrees:.2f}")
        self.scale.update()

    def begin(self, event):
        self.drag = event.position(), self.view.angle_degrees, self.view.scan.center()
        self.end = event.position()
        if not self.view.leveling:
            self.view.setCursor(CLOSED)
        self.view.update()

    def move(self, event):
        if self.drag is None:
            return
        self.end = event.position()
        if self.view.leveling:
            self.view.update()
            return
        start, angle, center = self.drag
        # NegPy measures positive angles counterclockwise. The control reads clockwise.
        result = rotation_drag_angle(
            -angle,
            (center.x(), center.y()),
            (start.x(), start.y()),
            (self.end.x(), self.end.y()),
            sensitivity=0.1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0,
        )
        self.view.set_angle(-result)

    def release(self, event):
        if self.drag is None:
            return
        self.move(event)
        start, angle, _ = self.drag
        self.drag = None
        if self.view.leveling:
            delta = self.end - start
            if delta.x() ** 2 + delta.y() ** 2 > 100:
                self.view.leave_rotation()
                self.view.set_angle(angle - straighten_delta_degrees(delta.x(), delta.y()))
        else:
            self.view.setCursor(GRAB)
        self.view.update()

    def paint(self, p, area):
        p.setPen(QPen(QColor(0, 0, 0, 120), 3))
        p.drawRect(area)
        p.setPen(QColor("white"))
        p.drawRect(area)
        if self.view.leveling:
            if self.drag:
                start = self.drag[0]
                for color, width in ((QColor(0, 0, 0, 128), 4), (QColor("#ffe4ad"), 2)):
                    p.setPen(QPen(color, width))
                    p.setBrush(color)
                    p.drawLine(start, self.end)
                    p.drawEllipse(start, 4, 4)
                    p.drawEllipse(self.end, 4, 4)
            return
        p.setPen(QColor(255, 252, 246, 73))
        for i in range(1, 10):
            x = area.left() + i * area.width() / 10
            p.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
        for i in range(1, 8):
            y = area.top() + i * area.height() / 8
            p.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
        p.setPen(QColor(255, 223, 171, 187))
        p.drawLine(QPointF(area.left(), area.center().y()), QPointF(area.right(), area.center().y()))


class AngleEntry(QLineEdit):
    def __init__(self, view, parent):
        super().__init__(parent)
        self.view = view
        self.setObjectName("crop_degrees")
        self.setAccessibleName(tr("Fine rotation in degrees"))
        action_tip(self, tr("Type the angle in degrees."), "crop_degrees")
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.setFont(font(13, "Menlo"))
        self.setStyleSheet(f"""
            QLineEdit {{color:{GOLD};background:transparent;border:1px solid transparent;padding:5px 3px;border-radius:5px}}
            QLineEdit:hover,QLineEdit:focus {{background:#171716;border-color:#514d47}}
        """)
        self.setFixedWidth(67)
        self.setText("0.00")
        self.select_on_press = False
        self.textEdited.connect(lambda: self.view.changed.emit())

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.select_on_press = event.reason() == Qt.FocusReason.MouseFocusReason
        self.selectAll()

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if self.select_on_press:
            self.select_on_press = False
            self.selectAll()

    def value(self):
        try:
            value = float(self.text().replace("−", "-").replace(",", "."))
        except ValueError:
            return None
        return angle_value(value) if isfinite(value) else None

    def focusOutEvent(self, event):
        value = self.value()
        if value is not None and value != self.view.angle_degrees:
            self.view.set_angle(value)
        else:
            self.view.changed.emit()
        self.setText(f"{self.view.angle_degrees:.2f}")
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.key() == Qt.Key.Key_Escape:
                self.setText(f"{self.view.angle_degrees:.2f}")
            self.view.setFocus()
        else:
            super().keyPressEvent(event)


class AngleScale(QWidget):
    def __init__(self, view, parent):
        super().__init__(parent)
        self.view = view
        self.setObjectName("crop_angle")
        self.setAccessibleName(tr("Fine rotation"))
        action_tip(self, tr("Drag to rotate. Hold Shift for fine control."), "crop_angle")
        self.setFixedHeight(50)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(GRAB)
        self.start = None

    def paintEvent(self, event):
        with painter(self) as p:
            p.setPen(QColor(GOLD) if self.hasFocus() else CLEAR)
            p.setBrush(QColor("#151514"))
            p.drawRoundedRect(QRectF(self.rect()), 8, 8)
            p.fillRect(QRectF(6, 0, self.width() - 12, 2), QColor(GOLD))
            p.setFont(font(11, "Menlo"))
            center = self.width() / 2
            angle = self.view.angle_degrees * 10
            limit = int(FINE_ROTATION_LIMIT * 10)
            radius = int(center / PITCH) + 1
            for mark in range(max(-limit, round(angle) - radius), min(limit, round(angle) + radius) + 1):
                offset = (mark - angle) * PITCH
                x = center + offset
                major = mark % 10 == 0
                p.setOpacity(clamp((center - abs(offset)) / (self.width() * 0.13), 0, 1))
                p.setPen(QPen(QColor(GOLD if not mark else PAPER if major else SECONDARY), 2 if major else 1))
                p.drawLine(QPointF(x, 36), QPointF(x, 24 if major else 30))
                if major:
                    p.drawText(QRectF(x - 28, 5, 56, 17), CENTER, signed(mark // 10) + "°")
            p.setOpacity(1)
            p.setPen(CLEAR)
            p.setBrush(QColor(GOLD))
            p.drawPolygon(QPolygonF([QPointF(center, 40), QPointF(center - 5, 46), QPointF(center + 5, 46)]))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = event.position().x()
            self.angle = self.view.angle_degrees
            self.setCursor(CLOSED)

    def mouseMoveEvent(self, event):
        if self.start is None:
            return
        delta = (self.start - event.position().x()) / (PITCH * 10)
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            delta *= 0.1
        self.angle = clamp(self.angle + delta, -FINE_ROTATION_LIMIT, FINE_ROTATION_LIMIT)
        self.start = event.position().x()
        self.view.set_angle(self.angle)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.mouseMoveEvent(event)
            self.start = None
            self.setCursor(GRAB)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = None
            self.view.set_angle(0)

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta:
            self.view.finish_angle()
            step = 0.01 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 0.1
            self.view.rotate_step(step if delta > 0 else -step)
        event.accept()
