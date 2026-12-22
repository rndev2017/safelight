"""The Darkroom frame boundary on an oriented, uncropped scan."""

from math import isclose

from PyQt6.QtCore import QPointF, QRectF, QSignalBlocker, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QFrame, QVBoxLayout, QWidget

from negpy.desktop.view.canvas.crop_guides import CropGuide, guide_shapes
from negpy.features.geometry.logic import mirror_normalized_rect, rotate_normalized_rect, translate_normalized_rect
from negpy.kernel.system.i18n import tr
from safelight_app.controls import action_tip
from safelight_app.orientation import Orientation, OrientationAction
from .rotation import RotationPanel, angle_value
from .scale import Scope
from .widgets import (
    BUTTON,
    CHECKED,
    CLOSED,
    EDGE,
    GOLD,
    GRAB,
    INK,
    PAPER,
    button,
    clamp,
    fit,
    image_rect,
    label,
    painter,
    panel,
    row,
    rule,
    symbol,
)

Box = tuple[float, float, float, float]
EDGES = ("nw", "n", "ne", "e", "se", "s", "sw", "w")


def _direction(edge):
    return int("e" in edge) - int("w" in edge), int("s" in edge) - int("n" in edge)


class CropView(QWidget):
    changed = pyqtSignal()
    detect = pyqtSignal()
    retry = pyqtSignal()

    def __init__(self, parent, image: QPixmap, box: Box):
        super().__init__(parent)
        self.image = image
        self.orientation = Orientation()
        self.angle_degrees = 0.0
        self.rotating = self.leveling = False
        self.saved = self.box = self.crop_bounds = tuple(box)
        self.busy = self.preview = self.detecting = False
        self.drag = self.lens = None
        self.hover = self.active = ""
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(tr("Crop Frame"))
        self._toolbar()
        self.rotation = RotationPanel(self)
        self._messages()
        self._arrange()

    def _toolbar(self):
        self.tools = panel(self)
        self.tools.setFixedHeight(68)
        layout = row(self.tools, 14, 10)
        self.title = label(tr("Crop Frame"), "font:20px Newsreader; padding:4px 7px 0 0")
        self.icon = label("")
        self.icon.setPixmap(symbol("crop").pixmap(22, 22))
        self.auto = button("crop_auto", tr("Auto Crop"), self._detect, text=True)
        action_tip(self.auto, tr("Find the picture in this scan."), "crop_auto")
        self.auto.setStyleSheet(
            BUTTON
            + f"""
            QPushButton {{background:{CHECKED}; border-color:{EDGE}; padding:0 13px}}
            QPushButton:hover {{background:#4a4033}}
        """
        )
        self.spin = QTimer(self)
        self.spin.timeout.connect(self._spin)
        switch = QFrame(self.tools)
        switch.setObjectName("aspect")
        switch.setStyleSheet("QFrame#aspect {background:#1f1f1e;border:1px solid #403e3b;border-radius:9px}")
        self.aspect = Scope((tr("Free"), tr("3:2")), tr("Aspect ratio"), switch)
        self.aspect.setObjectName("crop_aspect")
        self.aspect.setFixedSize(max(106, self.aspect.sizeHint().width()), 34)
        row(switch, 2).addWidget(self.aspect)
        switch.setFixedSize(self.aspect.size() + QSize(6, 6))
        self.aspect.currentChanged.connect(self._ratio)
        self.rotate = button("crop_rotate", tr("Rotate"), self.open_rotation, "rotate", text=True)
        action_tip(self.rotate, tr("Rotate and straighten"), "crop_rotate")
        self.grid = button("crop_grid", tr("Show Thirds"), self.update, "grid", check=True)
        self.reset_button = button("crop_reset", tr("Reset"), self.reset, text=True)
        action_tip(self.reset_button, tr("Return to the saved crop."), "crop_reset")
        self.reset_button.setEnabled(False)
        self.info = button("crop_help", tr("About Crop Frame"), self._help, "info", check=True)
        for item in (self.icon, self.title, self.auto, switch, rule(), self.rotate, self.grid, self.reset_button, self.info):
            layout.addWidget(item)

    def _messages(self):
        self.help_card = panel(self)
        help_layout = QVBoxLayout(self.help_card)
        help_layout.setContentsMargins(18, 15, 14, 15)
        help_layout.setSpacing(10)
        help_layout.addWidget(label(tr("Crop Frame"), "font:22px Newsreader"))
        for message in (
            tr("Choose Auto Crop to find the edges of this frame. Drag an edge to refine it. Drag inside to move the crop."),
            tr("Choose Rotate. Drag the picture or the scale. Hold Shift for smaller changes. Type an angle for an exact turn."),
            tr("Use Level to draw along a horizon or a vertical edge. Choose Crop to refine the edges."),
            tr("Preview shows the cropped print. Reset returns to the saved crop."),
            tr("Apply updates the Straight Proof for this frame with the same roll exposure and color. It keeps your print adjustments."),
            tr("Use Show Proof to compare the print with its proof. Open Compare Prints to see the original framing."),
        ):
            words = label(message, "font-size:13px")
            words.setWordWrap(True)
            help_layout.addWidget(words)
        self.help_card.hide()
        self.notice = panel(self)
        layout = row(self.notice, 14, 10)
        layout.setContentsMargins(14, 6, 14, 6)
        self.message = label("", "font-size:13px")
        self.retry_button = button("retry", tr("Retry"), self._retry, text=True)
        self.retry_button.setStyleSheet(BUTTON + f"QPushButton {{color:{GOLD}}}")
        layout.addWidget(self.message)
        layout.addWidget(self.retry_button)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.notice.hide)
        self.notice.hide()

    def set_detected(self, box: Box | None):
        self.cancel_detection()
        if box is None:
            self._notify(tr("Could not find the picture. Drag the edges to set the crop."), detection=True)
        else:
            self._change(self._locked(box) if self.aspect.currentIndex() else box)
            if not self.has_changes():
                self._notify(tr("This crop already fits the frame."), temporary=True)

    def _help(self):
        self.notice.hide()
        self.help_card.setVisible(self.info.isChecked())
        self._arrange()

    def close_help(self):
        if not self.info.isChecked():
            return False
        self.info.setChecked(False)
        self.help_card.hide()
        return True

    def _notify(self, text, *, detection=False, temporary=False):
        self.close_help()
        self.timer.stop()
        self.retry_detection = detection
        self.retry_button.setVisible(not temporary)
        self.message.setText(text)
        self.notice.show()
        self._arrange()
        if temporary:
            self.timer.start(2400)

    def _retry(self):
        self.notice.hide()
        if self.retry_detection:
            self._detect()
        else:
            self.retry.emit()

    def show_error(self, message: str):
        self.cancel_detection()
        self.set_busy(False)
        self._notify(message)

    def _spin(self):
        icon = QPixmap(32, 32)
        icon.fill(Qt.GlobalColor.transparent)
        with painter(icon) as p:
            p.setPen(QPen(QColor(EDGE), 4))
            p.drawEllipse(3, 3, 26, 26)
            p.setPen(QPen(QColor(GOLD), 4))
            p.drawArc(3, 3, 26, 26, self.spinner_angle * 16, 100 * 16)
        self.auto.setIcon(QIcon(icon))
        self.spinner_angle -= 30

    def _detect(self):
        if self.busy or self.detecting:
            return
        self.close_help()
        self.notice.hide()
        self.drag = self.lens = None
        self.detecting = True
        self.tools.setEnabled(False)
        self.auto.setIconSize(QSize(16, 16))
        self.spinner_angle = 0
        self._spin()
        self.spin.start(70)
        self._arrange()
        self.detect.emit()

    def cancel_detection(self):
        if not self.detecting:
            return
        self.spin.stop()
        self.detecting = False
        self.auto.setIcon(QIcon())
        self.tools.setEnabled(not self.busy)
        self._arrange()

    @property
    def editing_angle(self):
        return self.rotation.entry.hasFocus()

    def has_pending_angle(self):
        value = self.rotation.entry.value()
        return self.editing_angle and value is not None and value != self.angle_degrees

    def finish_angle(self):
        if self.editing_angle:
            self.setFocus()

    def set_image(self, image):
        self.image = image
        if self.aspect.currentIndex():
            # NegPy trims empty corners. Use the same bounds for each angle to avoid cumulative loss.
            self.box = self._locked(self.crop_bounds)
        if not self.preview:
            self.scan = fit(self.stage, image.width() / image.height())
        self.update()

    def open_rotation(self):
        if self.detecting or self.busy or self.preview:
            return
        self.close_help()
        self.notice.hide()
        self.rotating = True
        self.active = self.hover = ""
        self.drag = self.lens = None
        self.setCursor(GRAB)
        self._arrange()
        self.setFocus()

    def toggle_level(self):
        self.finish_angle()
        self.leveling = not self.leveling
        self.rotation.drag = None
        self.rotation.level.setChecked(self.leveling)
        self.rotation.hint.setVisible(self.leveling)
        self.setCursor(Qt.CursorShape.CrossCursor if self.leveling else GRAB)
        self.update()

    def leave_rotation(self):
        if self.leveling:
            self.toggle_level()
        else:
            self.close_rotation()

    def close_rotation(self):
        self.finish_angle()
        self.rotating = self.leveling = False
        self.rotation.level.setChecked(False)
        self.rotation.drag = None
        self.unsetCursor()
        self._arrange()
        self.setFocus()

    def turn(self, action: OrientationAction):
        if self.busy or self.detecting or self.preview:
            return
        self.finish_angle()
        if action in (OrientationAction.ROTATE_LEFT, OrientationAction.ROTATE_RIGHT):
            box = rotate_normalized_rect(self.crop_bounds, -int(action))
        else:
            box = mirror_normalized_rect(self.crop_bounds, action == OrientationAction.FLIP_HORIZONTAL)
            self.angle_degrees = -self.angle_degrees or 0.0
        self.orientation = self.orientation.changed(action)
        self._change(box)

    def set_angle(self, angle):
        if self.busy or self.detecting or self.preview:
            return
        angle = angle_value(angle)
        if angle != self.angle_degrees:
            self.angle_degrees = angle
            self._change()

    def rotate_step(self, degrees):
        self.set_angle(self.angle_degrees + degrees)

    def reset_rotation(self):
        self.rotation.entry.setText(f"{self.angle_degrees:.2f}")
        self.finish_angle()
        box = rotate_normalized_rect(self.crop_bounds, self.orientation.quarter_turns)
        if self.orientation.mirror:
            box = mirror_normalized_rect(box, horizontal=True)
        self.orientation = Orientation()
        self.angle_degrees = 0.0
        self._change(box)

    def has_changes(self):
        if self.orientation != Orientation() or self.angle_degrees:
            return True
        return any(not isclose(a, b, abs_tol=1e-9) for a, b in zip(self.box, self.saved))

    def reset(self):
        self.cancel_detection()
        self.close_help()
        with QSignalBlocker(self.aspect):
            self.aspect.setCurrentIndex(0)
        self.orientation = Orientation()
        self.angle_degrees = 0.0
        self._change(self.saved)

    def set_busy(self, busy):
        self.busy = busy
        self.rotation.panel.setEnabled(not busy)
        self.tools.setEnabled(not (busy or self.detecting))
        if busy:
            self.close_help()
            self.notice.hide()
            self.drag = self.lens = None
            self.hover = self.active = ""
            self.unsetCursor()
        self.update()

    def set_preview(self, preview):
        self.finish_angle()
        self.preview = preview
        self.close_help()
        self.notice.hide()
        self.rotation.drag = self.rotation.scale.start = None
        self.drag = self.lens = None
        self.hover = self.active = ""
        self.unsetCursor()
        self._arrange()

    def _change(self, box=None):
        self.notice.hide()
        if box is not None:
            self.box = self.crop_bounds = tuple(box)
        self.rotation.sync()
        self.reset_button.setEnabled(self.has_changes() or bool(self.aspect.currentIndex()))
        self.update()
        self.changed.emit()

    def _locked(self, box):
        source = self._rect(box, image_rect(self.image))
        return self._normalized(fit(source, 1.5 if source.width() >= source.height() else 2 / 3))

    def _ratio(self, locked):
        self._change(self._locked(self.box) if locked else self.box)

    def _arrange(self):
        gap = round(clamp(min(self.width(), self.height() + 74) * 0.028, 16, 36))
        self.stage = QRectF(self.rect()).adjusted(max(22, gap), gap, -max(22, gap), -gap)
        self.tools.setVisible(not self.preview and not self.rotating)
        self.rotation.panel.setVisible(not self.preview and self.rotating)
        self.rotation.hint.setVisible(not self.preview and self.leveling)
        if self.rotating and not self.preview:
            self.rotation.arrange()
            self.stage.setBottom(self.rotation.panel.y() - gap)
            self.scan = fit(self.stage, self.image.width() / self.image.height())
            self.setCursor(Qt.CursorShape.CrossCursor if self.leveling else CLOSED if self.rotation.drag else GRAB)
        elif not self.preview:
            compact = self.width() < 760
            self.tools.layout().setSpacing(5 if compact else 10)
            self.icon.setVisible(not compact)
            self.title.setVisible(not compact)
            self.tools.adjustSize()
            self.tools.move((self.width() - self.tools.width()) // 2, self.height() - self.tools.height() - 16)
            self.stage.setBottom(self.tools.y() - gap)
            self.scan = fit(self.stage, self.image.width() / self.image.height())
        if not self.help_card.isHidden():
            width = min(326, self.width() - 32)
            self.help_card.setFixedWidth(width)
            self.help_card.resize(width, self.help_card.layout().totalHeightForWidth(width))
            self.help_card.move(self.width() - self.help_card.width() - 12, round(self.stage.bottom()) - self.help_card.height() - 10)
        if not self.notice.isHidden():
            limit = max(120, self.width() - 150)
            self.message.setWordWrap(self.message.fontMetrics().horizontalAdvance(self.message.text()) > limit)
            self.message.setMaximumWidth(limit)
            self.notice.adjustSize()
            self.notice.move((self.width() - self.notice.width()) // 2, round(self.stage.bottom()) - self.notice.height() - 16)
        self.update()

    def resizeEvent(self, event):
        self._arrange()

    @staticmethod
    def _rect(box, area):
        x, y, right, bottom = box
        return QRectF(area.x() + x * area.width(), area.y() + y * area.height(), (right - x) * area.width(), (bottom - y) * area.height())

    def _normalized(self, rect):
        w, h = self.image.width(), self.image.height()
        rect = rect.intersected(image_rect(self.image))
        return (rect.left() / w, rect.top() / h, rect.right() / w, rect.bottom() / h)

    def bounds(self):
        return self._rect(self.box, self.scan)

    def _hit(self, point):
        area = self.bounds()
        if not area.adjusted(-16, -16, 16, 16).contains(point):
            return ""
        x = min(16, area.width() / 3)
        y = min(16, area.height() / 3)
        vertical = "n" if point.y() < area.top() + y else "s" if point.y() > area.bottom() - y else ""
        horizontal = "w" if point.x() < area.left() + x else "e" if point.x() > area.right() - x else ""
        return vertical + horizontal or "move"

    def _hover(self, edge):
        if edge == self.hover:
            return
        self.hover = edge
        cursor = Qt.CursorShape
        if edge == "move":
            self.setCursor(GRAB)
        elif edge in ("nw", "se"):
            self.setCursor(cursor.SizeFDiagCursor)
        elif edge in ("sw", "ne"):
            self.setCursor(cursor.SizeBDiagCursor)
        elif edge:
            self.setCursor(cursor.SizeHorCursor if edge in ("w", "e") else cursor.SizeVerCursor)
        else:
            self.unsetCursor()
        self.update()

    def _adjust(self, box, edge, dx, dy):
        width, height = self.image.width(), self.image.height()
        if edge == "move":
            self._change(translate_normalized_rect(box, dx / width, dy / height))
            return
        area = self._rect(box, image_rect(self.image))
        # Hold the opposite corner or the opposite edge midpoint still.
        sx, sy = _direction(edge)
        anchor = area.center() - QPointF(sx * area.width(), sy * area.height()) / 2
        x, y = anchor.x(), anchor.y()
        max_w = x if sx < 0 else width - x if sx > 0 else 2 * min(x, width - x)
        max_h = y if sy < 0 else height - y if sy > 0 else 2 * min(y, height - y)
        w = clamp(area.width() + sx * dx, min(area.width(), width * 0.07), max_w)
        h = clamp(area.height() + sy * dy, min(area.height(), height * 0.07), max_h)
        if self.aspect.currentIndex():
            ratio = area.width() / area.height()
            w = w if not sy or (sx and abs(dx) > abs(dy) * ratio) else h * ratio
            w = min(w, max_w, max_h * ratio)
            h = w / ratio
        rect = QRectF(x - (1 - sx) * w / 2, y - (1 - sy) * h / 2, w, h)
        self._change(self._normalized(rect))

    def nudge(self, dx, dy):
        if not (self.busy or self.preview or self.detecting or self.drag or self.rotating):
            self._hover("")
            self._adjust(self.box, self.active or "move", dx, dy)

    def mousePressEvent(self, event):
        self.close_help()
        if self.busy or self.preview or self.detecting or event.button() != Qt.MouseButton.LeftButton:
            return
        if self.rotating:
            if self.scan.contains(event.position()):
                self.rotation.begin(event)
            return
        edge = self._hit(event.position())
        if not edge:
            return
        self.notice.hide()
        self.active = edge
        self._hover(edge)
        self.drag = self.box, edge, event.position()
        if edge == "move":
            self.setCursor(CLOSED)
        else:
            self.lens = event.position()
        self.update()

    def mouseMoveEvent(self, event):
        if self.busy or self.preview or self.detecting:
            return
        if self.rotating:
            self.rotation.move(event)
            return
        if not self.drag:
            self._hover(self._hit(event.position()))
            return
        box, edge, start = self.drag
        delta = event.position() - start
        if edge != "move":
            self.lens = event.position()
        self._adjust(box, edge, delta.x() * self.image.width() / self.scan.width(), delta.y() * self.image.height() / self.scan.height())

    def mouseReleaseEvent(self, event):
        if self.rotating and event.button() == Qt.MouseButton.LeftButton:
            self.rotation.release(event)
            return
        if self.drag and event.button() == Qt.MouseButton.LeftButton:
            self.drag = self.lens = None
            self.hover = ""
            self.unsetCursor()
            self._hover(self._hit(event.position()))
            self.update()

    def leaveEvent(self, event):
        if not self.drag:
            self._hover("")

    def focusInEvent(self, event):
        if event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            self._hover("")
            self.active = "w" if event.reason() == Qt.FocusReason.BacktabFocusReason else "move"
            self.update()

    def focusOutEvent(self, event):
        self.active = ""
        self.update()

    def focusNextPrevChild(self, forward):
        if self.hasFocus() and not (self.preview or self.busy or self.detecting or self.rotating):
            edges = ("move", *EDGES)
            index = edges.index(self.active or "move") + (1 if forward else -1)
            if 0 <= index < len(edges):
                self._hover("")
                self.active = edges[index]
                self.update()
                return True
        return super().focusNextPrevChild(forward)

    def paintEvent(self, event):
        with painter(self) as p:
            p.fillRect(self.rect(), QColor("white"))
            source = image_rect(self.image)
            if self.preview:
                crop = self._rect(self.box, source)
                p.drawPixmap(fit(self.stage, crop.width() / crop.height()), self.image, crop)
                return
            p.drawPixmap(self.scan, self.image, source)
            area = self.bounds()
            mask = QPainterPath()
            mask.addRect(self.scan)
            mask.addRect(area)
            p.fillPath(mask, QColor(8, 8, 8, 158))
            if self.rotating:
                self.rotation.paint(p, area)
                return
            if self.grid.isChecked():
                p.setPen(QColor(255, 255, 255, 140))
                for a, b in guide_shapes(CropGuide.THIRDS, area.width(), area.height()):
                    p.drawLine(area.topLeft() + QPointF(*a), area.topLeft() + QPointF(*b))
            self._handles(p, area)
            if self.lens is not None and self.drag:
                self._loupe(p, area, self.drag[1])

    def _handles(self, p, area):
        active = self.hover or self.active
        p.setPen(QPen(QColor(0, 0, 0, 120), 3))
        p.drawRect(area)
        p.setPen(QColor(GOLD if active == "move" and not self.hover else "white"))
        p.drawRect(area)
        for edge in EDGES:
            sx, sy = _direction(edge)
            center = area.center() + QPointF(sx * area.width(), sy * area.height()) / 2
            if sx and sy:
                corner = center + QPointF(sx, sy) * 8
                path = QPainterPath(corner - QPointF(sx * 15, 0))
                path.lineTo(corner)
                path.lineTo(corner - QPointF(0, sy * 15))
            else:
                delta = QPointF(sy, sx) * 11
                path = QPainterPath(center - delta)
                path.lineTo(center + delta)
            for color, extra in ((QColor(0, 0, 0, 140), 2), (QColor(GOLD if edge == active else "white"), 0)):
                pen = QPen(color, (3 if sx and sy else 4) + extra)
                pen.setCapStyle(Qt.PenCapStyle.SquareCap if sx and sy else Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
                p.setPen(pen)
                p.drawPath(path)

    def _loupe(self, p, area, edge):
        x = area.left() if "w" in edge else area.right() if "e" in edge else clamp(self.lens.x(), area.left(), area.right())
        y = area.top() if "n" in edge else area.bottom() if "s" in edge else clamp(self.lens.y(), area.top(), area.bottom())
        side = clamp(self.scan.width() * 0.17, 96, 174)
        left = self.scan.left() + 18 if x > self.scan.center().x() else self.scan.right() - side - 18
        lens = QRectF(left, self.scan.top() + 18, side, side)
        scale = self.image.width() / self.scan.width()
        center = (QPointF(x, y) - self.scan.topLeft()) * scale
        sample = max(self.image.width(), self.image.height()) * (110 / 1600)
        source = QRectF(0, 0, sample, sample)
        source.moveCenter(center)
        circle = QPainterPath()
        circle.addEllipse(lens)
        p.save()
        p.setClipPath(circle)
        p.fillPath(circle, QColor(INK))
        p.drawPixmap(lens, self.image, source)
        for color, width in ((QColor(0, 0, 0, 110), 3), (QColor("white"), 1)):
            p.setPen(QPen(color, width))
            if "w" in edge or "e" in edge:
                p.drawLine(QPointF(lens.center().x(), lens.top()), QPointF(lens.center().x(), lens.bottom()))
            if "n" in edge or "s" in edge:
                p.drawLine(QPointF(lens.left(), lens.center().y()), QPointF(lens.right(), lens.center().y()))
        p.restore()
        p.setPen(QPen(QColor(PAPER), 5))
        p.drawPath(circle)
        p.setPen(QPen(QColor(INK), 3))
        p.drawPath(circle)
