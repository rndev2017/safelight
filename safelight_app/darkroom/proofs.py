"""Test strip, filter pack and split views of NegPy's whole-frame proofs."""

from math import cos, degrees, pi, sin
from functools import partial

from PyQt6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QPainterPath, QPen
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from negpy.features.exposure import analysis
from negpy.kernel.system.i18n import tr
from safelight_app.controls import action_tip
from .widgets import (
    CENTER,
    CLEAR,
    CLOSED,
    GOLD,
    GRAB,
    HAND,
    INK,
    PAPER,
    Grip,
    button,
    clamp,
    fit,
    font,
    image_rect,
    label,
    painter,
    panel,
    pin,
    row,
    rule,
    symbol,
    tool,
)

# The rings are two paths around the center of the five-by-five NegPy grid.
RINGS = ((14, 19, 24, 23, 22, 21, 20, 15, 10, 5, 0, 1, 2, 3, 4, 9), (13, 18, 17, 16, 11, 6, 7, 8))
PALETTE = (
    "#ecd36f",
    "#f4ac65",
    "#eb816a",
    "#ec7897",
    "#df74ae",
    "#bc80ce",
    "#9c87df",
    "#8399e3",
    "#77aee9",
    "#75c6df",
    "#71d0c7",
    "#77cda2",
    "#8ccb83",
    "#b2d678",
    "#d6d872",
    "#e6da6f",
)
SAMPLE_RATIO = 1.12


def axis_text(tone, vertical, index):
    if tone:
        return f"R{analysis.STRIP_GRADES[index]:g}" if vertical else f"{analysis.STRIP_DENSITIES[index]:.1f}"
    n = analysis.ring_cc(index)
    return f"{n:+g}".replace("-", "−") if n else "0"


def circle(radius):
    return QRectF(-radius, -radius, radius * 2, radius * 2)


def polar(radius, theta):
    return QPointF(radius * cos(theta), -radius * sin(theta))


class Filters(QWidget):
    chosen = pyqtSignal(int)

    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(240, 240)
        self.setAccessibleName(tr("Color Wheel"))
        self.setCursor(HAND)
        self.index = None
        self.cells = {}
        for ring, inner, outer in zip(RINGS, (55, 25), (85, 55), strict=True):
            half = pi / len(ring)
            for i, index in enumerate(ring):
                angle = i * half * 2
                path = QPainterPath()
                path.arcMoveTo(circle(outer), degrees(angle - half))
                path.arcTo(circle(outer), degrees(angle - half), degrees(2 * half))
                path.arcTo(circle(inner), degrees(angle + half), -degrees(2 * half))
                path.closeSubpath()
                color = QColor(PALETTE[i * 16 // len(ring)])
                if inner == 25:
                    color.setAlphaF(0.64)
                self.cells[index] = path, color, polar((inner + outer) / 2, angle)
        center = QPainterPath()
        center.addEllipse(circle(25))
        self.cells[12] = center, QColor(PAPER), QPointF()

    def paintEvent(self, event):
        p = painter(self)
        p.translate(120, 120)
        p.setFont(font(11))
        p.setPen(QColor(PAPER))
        for angle, title in ((0, tr("Magenta")), (90, tr("Yellow")), (-90, tr("Blue"))):
            p.save()
            p.rotate(angle)
            p.drawText(QRectF(-60, -119, 120, 20), CENTER, title)
            p.restore()
        p.drawText(QRectF(-60, 99, 120, 20), CENTER, tr("Green"))
        p.setPen(QColor("#494744"))
        p.setBrush(QColor(INK))
        p.drawEllipse(circle(97))
        for i in range(80):
            p.setPen(QColor("#79756e" if i % 5 else PAPER))
            p.drawLine(QPointF(0, -94), QPointF(0, -91 if i % 5 else -87))
            p.rotate(4.5)
        p.setPen(QPen(QColor(INK), 1.5))
        p.setBrush(QColor(PAPER))
        p.drawEllipse(circle(55))
        for path, color, _ in self.cells.values():
            p.setBrush(color)
            p.drawPath(path)
        if self.index is not None:
            p.setPen(QPen(QColor("white"), 2))
            p.setBrush(QColor(INK))
            p.drawEllipse(self.cells[self.index][2], 7, 7)

    def mousePressEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            point = event.position() - QPointF(120, 120)
            for index, (path, _, _) in self.cells.items():
                if path.contains(point):
                    self.chosen.emit(index)
                    break

    mouseMoveEvent = mousePressEvent


class GradeScale(QWidget):
    chosen = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setFixedSize(150, 52)
        self.setCursor(HAND)
        self.setAccessibleName(tr("Contrast"))
        self.setToolTip(tr("Lower grades give more contrast."))
        self.grade = 2

    def paintEvent(self, event):
        p = painter(self)
        p.setPen(QColor(PAPER))
        p.setFont(font(13))
        p.drawText(QRectF(2, 0, 98, 21), Qt.AlignmentFlag.AlignVCenter, tr("Contrast"))
        p.setPen(QColor(GOLD))
        p.setFont(font(12, "Menlo"))
        p.drawText(QRectF(100, 0, 48, 21), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, axis_text(True, True, self.grade))
        p.setBrush(QColor("#131312"))
        p.setPen(CLEAR)
        p.drawRoundedRect(QRectF(0, 25, 150, 26), 6, 6)
        p.setPen(QColor(GOLD))
        p.drawLine(3, 25, 147, 25)
        for n in range(21):
            p.setPen(QColor("#99948c" if n % 5 else PAPER))
            x = 9 + n * 6.6
            p.drawLine(QPointF(x, 31), QPointF(x, 35 if n % 5 else 40))
        p.setPen(QColor(GOLD))
        p.drawText(QRectF(self.grade * 33, 38, 18, 12), CENTER, "▲")

    def mousePressEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.chosen.emit(clamp(round((event.position().x() - 9) / 33), 0, 4))

    mouseMoveEvent = mousePressEvent


def badge(p, bounds, text):
    p.setPen(CLEAR)
    p.setBrush(QColor(23, 23, 23, 235))
    p.drawRoundedRect(bounds, 5, 5)
    p.setPen(QColor(PAPER))
    p.setFont(font(11, "Menlo"))
    p.drawText(bounds, CENTER, text.upper())


def tick(p, point):
    p.setBrush(QColor(INK))
    p.setPen(CLEAR)
    p.drawEllipse(point, 9, 9)
    p.setPen(QPen(QColor(GOLD), 1.6))
    p.drawLine(point + QPointF(-4, 0), point + QPointF(-1, 3))
    p.drawLine(point + QPointF(-1, 3), point + QPointF(5, -3))


class ProofTable(QWidget):
    select = pyqtSignal(int)
    change_tool = pyqtSignal(str)
    compare = pyqtSignal()
    changed = pyqtSignal()
    help_requested = pyqtSignal()

    def __init__(self, parent, current, monochrome):
        super().__init__(parent)
        self.motion = QVariantAnimation(self)
        self.motion.setDuration(180)
        self.motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.motion.valueChanged.connect(lambda _: self.update())
        self.current = self.preview = current
        self.ratio = current.width() / current.height()
        self.images = []
        self.index = None
        self.nearest = 12
        self.tone = True
        self.view = "direct"
        self.review = self.detail = self.holding = False
        self.split = True
        self.divider = 0.5
        self.sample = QPointF(0.55, 0.52)
        self.span = min(0.36, 0.88 * SAMPLE_RATIO / self.ratio)
        self.drag = None
        self.pack_pos = None
        self.cells = {}
        self.setMouseTracking(True)
        self.setAccessibleName(tr("Compare Prints"))
        self._toolbar(monochrome)
        self._comparison_bar()
        self._filter_pack()
        self.status = label(tr("Preparing comparisons…"), "background:#262523;padding:8px 14px;border-radius:6px", self)
        self.status.adjustSize()
        self.refresh()

    def _toolbar(self, monochrome):
        self.tools = panel(self)
        layout = row(self.tools, 10)
        self.tone_button = tool("tone", tr("Tone"), lambda: self.change_tool.emit("tone"), "tone", check=True)
        self.color_button = tool("wheel", tr("Color"), lambda: self.change_tool.emit("color"), "ring", check=True)
        self.color_button.setVisible(not monochrome)
        self.direct = tool("direct", tr("Strip"), partial(self.set_view, "direct"), "overlay", check=True)
        self.loupe = tool("detail_grid", tr("Loupe"), partial(self.set_view, "loupe"), "loupe", check=True)
        self.frames = tool("full_frames", tr("Full Frames"), partial(self.set_view, "frames"), "grid", 82, check=True)
        self.grade = GradeScale()
        self.grade.chosen.connect(lambda r: self.select.emit(r * 5 + self.nearest % 5))
        self.readout = QWidget()
        self.readout.setFixedSize(150, 52)
        self.readout.setStyleSheet("background:transparent")
        self.values = []
        for top in (2, 26):
            title = label("", "font-size:13px", self.readout)
            title.setGeometry(0, top, 96, 23)
            value = label("", f"font:12px Menlo; color:{GOLD}", self.readout)
            value.setGeometry(92, top, 58, 23)
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.values.append((title, value))
        self.info = button("keys", tr("Help"), self.help_requested.emit, "info")
        for item in (
            self.tone_button,
            self.color_button,
            rule(),
            self.direct,
            self.loupe,
            self.frames,
            rule(),
            self.grade,
            self.readout,
            self.info,
        ):
            if item.width() == 1:
                layout.addSpacing(6)
            layout.addWidget(item)
            if item.width() == 1:
                layout.addSpacing(6)
        self.tools.setFixedHeight(68)

    def _comparison_bar(self):
        self.review_bar = panel(self)
        layout = row(self.review_bar, 12, 8)
        self.whole = button("whole", tr("Whole Frame"), partial(self.set_detail, False), "expand", text=True, check=True)
        self.region = button("detail", tr("Detail"), partial(self.set_detail, True), "loupe", text=True, check=True)
        self.wipe = button("split", tr("Split"), self.toggle_split, "split", text=True, check=True)
        self.more = button("keys", tr("Help"), self.help_requested.emit, "info")
        for item in (self.whole, self.region, rule(), self.wipe, self.more):
            layout.addWidget(item)
        self.review_bar.setFixedHeight(68)

    def _filter_pack(self):
        self.pack = panel(self)
        layout = QVBoxLayout(self.pack)
        layout.setContentsMargins(12, 6, 12, 12)
        header = row()
        self.grip = Grip(self.pack, tr("Move the filter pack."))
        self.grip.dragged.connect(self.move_pack)
        header.addWidget(self.grip)
        title = label(tr("Filter pack"), "font:22px Newsreader;padding-top:5px")
        title.setAlignment(CENTER)
        header.addWidget(title, 1)
        header.addWidget(button("neutral", tr("Neutral"), lambda: self.select.emit(12), "reset", size=28))
        layout.addLayout(header)
        self.filters = Filters(self.pack)
        self.filters.chosen.connect(self.select)
        layout.addWidget(self.filters)
        self.pack.setFixedSize(264, 302)

    def move_pack(self, delta):
        self.pack_pos = QPointF(self.pack.pos()) + delta
        self.arrange()

    def view_name(self):
        if self.view == "frames":
            return tr("Full Frames")
        if self.view == "loupe":
            return tr("Loupe")
        return tr("Strip") if self.tone else tr("Wheel")

    def transition(self, origin):
        self.motion.stop()
        self.refresh()
        if self.isVisible() and origin != self.print_rect and not origin.isEmpty():
            self.motion.setStartValue(origin)
            self.motion.setEndValue(self.print_rect)
            self.motion.start()

    def set_view(self, view):
        origin = self.print_rect
        self.view = view
        self.transition(origin)

    def set_detail(self, detail):
        origin = self.target() if detail else self.print_rect
        self.detail = detail
        self.transition(origin)

    def toggle_split(self):
        self.split = not self.split
        self.refresh()

    def toggle_review(self):
        origin = self.target() if not self.review and self.view == "loupe" else self.print_rect
        self.review = not self.review
        self.split = True
        self.detail = self.review and self.view == "loupe"
        self.transition(origin)

    def hold(self, pressed):
        if self.holding != pressed:
            self.holding = pressed
            self.refresh()

    def refresh(self):
        self.drag = None
        self.tools.setVisible(not self.review)
        self.review_bar.setVisible(self.review)
        self.whole.setChecked(not self.detail)
        self.region.setChecked(self.detail)
        self.wipe.setChecked(self.split)
        self.tone_button.setChecked(self.tone)
        self.color_button.setChecked(not self.tone)
        self.direct.setText(tr("Strip") if self.tone else tr("Wheel"))
        self.direct.setAccessibleName(self.direct.text())
        action_tip(self.direct, self.direct.text(), "direct")
        self.direct.setIcon(symbol("overlay" if self.tone else "circle"))
        for widget, view in ((self.direct, "direct"), (self.loupe, "loupe"), (self.frames, "frames")):
            widget.setChecked(self.view == view)
        direct = self.view == "direct" and not self.review
        self.pack.setVisible(direct and not self.tone and not self.holding)
        self.grade.setVisible(direct and self.tone)
        self.readout.setVisible(not (direct and self.tone))
        self.status.setVisible(not self.images)
        self.grade.setEnabled(bool(self.images))
        self.filters.setEnabled(bool(self.images))
        self.arrange()
        self.refresh_selection()
        self.changed.emit()

    def refresh_selection(self):
        self.filters.index = self.index
        self.filters.update()
        self.grade.grade = self.nearest // 5
        self.grade.update()
        for vertical, (title, value) in enumerate(self.values):
            title.setText((tr("Density"), tr("Contrast"))[vertical] if self.tone else (tr("Yellow"), tr("Magenta"))[vertical])
            n = self.nearest // 5 if vertical else self.nearest % 5
            text = axis_text(self.tone, vertical, n) + ("" if self.tone else " cc")
            value.setText(text if self.index is not None else "–")
        self.update()

    def arrange(self):
        self.space = QRectF(self.rect()).adjusted(24, 24, -24, -108)
        self.status.move((self.width() - self.status.width()) // 2, round(self.space.center().y() - self.status.height() / 2))
        for bar in (self.tools, self.review_bar):
            bar.layout().activate()
            bar.resize(bar.sizeHint().width(), 68)
            bar.move((self.width() - bar.width()) // 2, self.height() - 84)
        area = QRectF(self.space)
        if self.review and self.detail:
            self.print_rect = fit(area, SAMPLE_RATIO)
        else:
            if not self.review and self.view == "direct" and not self.tone:
                area.adjust(self.pack.width() + 30, 0, 0, 0)
                start = QPointF(27, area.center().y() - self.pack.height() / 2)
                pin(self.pack, self.pack_pos or start, self.space.adjusted(-14, -14, 14, 14))
            if not self.review and self.view == "loupe":
                area.setWidth(area.width() * 0.57)
            self.print_rect = fit(area, self.ratio)

    def resizeEvent(self, event):
        self.motion.stop()
        self.arrange()

    def source(self):
        w = self.span
        h = w * self.ratio / SAMPLE_RATIO
        return QRectF(clamp(self.sample.x() - w / 2, 0, 1 - w), clamp(self.sample.y() - h / 2, 0, 1 - h), w, h)

    def target(self):
        return self.map_region(self.print_rect)

    def map_region(self, bounds):
        s = self.source()
        return QRectF(
            bounds.x() + bounds.width() * s.x(),
            bounds.y() + bounds.height() * s.y(),
            s.width() * bounds.width(),
            s.height() * bounds.height(),
        )

    def draw_photo(self, p, image, area, detail=False):
        src = image_rect(image)
        p.drawPixmap(area, image, self.map_region(src) if detail else src)

    def band(self):
        area = self.print_rect
        return QRectF(area.left(), area.top() + area.height() * clamp(self.sample.y() - 0.17, 0, 0.66), area.width(), area.height() * 0.34)

    def paintEvent(self, event):
        p = painter(self)
        p.fillRect(self.rect(), QColor("white"))
        self.cells = {}
        area = self.print_rect
        detail = self.review and self.detail
        if self.holding:
            self.draw_photo(p, self.current, area, detail)
            badge(p, QRectF(area.x() + 14, area.y() + 14, 78, 27), tr("Current"))
            return
        if self.review or self.view != "frames" or not self.images:
            p.save()
            if self.motion.state() == QVariantAnimation.State.Running:
                bounds = self.motion.currentValue()
                p.translate(bounds.topLeft())
                p.scale(bounds.width() / area.width(), bounds.height() / area.height())
                p.translate(-area.topLeft())
            self.draw_photo(p, self.preview, area, detail)
            if self.review and self.split:
                self._draw_split(p)
            p.restore()
        if not self.review and self.images:
            if self.view != "direct":
                self._draw_grid(p)
            elif self.tone:
                self._draw_strip(p)

    def _draw_split(self, p):
        area = self.print_rect
        x = area.x() + area.width() * self.divider
        p.save()
        p.setClipRect(QRectF(area.x(), area.y(), x - area.x(), area.height()))
        self.draw_photo(p, self.current, area, self.detail)
        p.restore()
        badge(p, QRectF(area.left() + 14, area.y() + 14, 78, 27), tr("Current"))
        badge(p, QRectF(area.right() - 92, area.y() + 14, 78, 27), tr("Preview"))
        p.setPen(QPen(QColor("white"), 2))
        p.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
        y = area.center().y()
        p.setBrush(QColor("white"))
        p.drawEllipse(QPointF(x, y), 18, 18)
        p.setPen(QColor(INK))
        p.setFont(font(19))
        p.drawText(QRectF(x - 18, y - 18, 36, 36), CENTER, "‹ ›")

    def _draw_strip(self, p):
        band = self.band()
        p.fillRect(band.adjusted(-2, -2, 2, 5), QColor(0, 0, 0, 50))
        for x in (band.x() - 24, band.right()):
            p.setPen(CLEAR)
            p.setBrush(QColor("#292826"))
            side = QRectF(x, band.center().y() - 27, 24, 54)
            p.drawRoundedRect(side, 5, 5)
            symbol("grip").paint(p, side.toRect())
        p.fillRect(band, QColor("#fffdf5"))
        p.setFont(font(12, "Menlo"))
        for i in range(5):
            index = self.nearest // 5 * 5 + i
            cell = QRectF(band.x() + i * band.width() / 5, band.y(), band.width() / 5, band.height())
            self.cells[index] = cell
            selected = index == self.index
            if selected:
                p.fillRect(cell, QColor(INK))
                tick(p, QPointF(cell.right() - 16, cell.bottom() - 13))
            p.save()
            p.setClipRect(cell.adjusted(4 if selected or not i else 1, 4, -4 if selected or i == 4 else -1, -27))
            self.draw_photo(p, self.images[index], self.print_rect)
            p.restore()
            p.setPen(QColor(PAPER if selected else INK))
            p.drawText(QRectF(cell.x(), cell.bottom() - 27, cell.width(), 27), CENTER, axis_text(True, False, i))

    def _draw_grid(self, p):
        bounds = QRectF(self.space)
        zoom = self.view == "loupe"
        if zoom:
            bounds.setLeft(bounds.left() + bounds.width() * 0.57 + 24)
            target = self.target()
            p.setBrush(Qt.BrushStyle.NoBrush)
            for color, width in ((QColor(0, 0, 0, 100), 3), (QColor("white"), 1)):
                p.setPen(QPen(color, width))
                p.drawRect(target)
                c = target.center()
                p.drawLine(c - QPointF(7, 0), c + QPointF(7, 0))
                p.drawLine(c - QPointF(0, 7), c + QPointF(0, 7))
            p.setBrush(QColor("white"))
            for point in (target.topLeft(), target.topRight(), target.bottomLeft()):
                p.drawRect(QRectF(point - QPointF(3, 3), point + QPointF(3, 3)))
            p.drawEllipse(target.bottomRight(), 6, 6)
        grid = fit(bounds.adjusted(42, 22, 0, 0), SAMPLE_RATIO if zoom else self.ratio)
        p.setFont(font(12, "Menlo"))
        for row_index in range(5):
            r = 4 - row_index if not self.tone else row_index
            for c in range(5):
                index = r * 5 + c
                w, h = grid.width() / 5, grid.height() / 5
                cell = QRectF(grid.x() + c * w, grid.y() + row_index * h, w, h)
                self.cells[index] = cell
                p.setPen(QColor("#524e49"))
                if row_index == 0:
                    p.drawText(QRectF(cell.x(), grid.y() - 22, w, 20), CENTER, ("" if self.tone else "Y") + axis_text(self.tone, False, c))
                if c == 0:
                    p.drawText(QRectF(grid.x() - 42, cell.y(), 40, h), CENTER, ("" if self.tone else "M") + axis_text(self.tone, True, r))
                if index == self.index:
                    p.fillRect(cell.adjusted(-1, -1, 1, 1), QColor(INK))
                    p.fillRect(cell.adjusted(1, 1, -1, -1), QColor("white"))
                self.draw_photo(p, self.images[index], cell.adjusted(2.5, 2.5, -2.5, -2.5), zoom)
                if index == self.index:
                    tick(p, cell.bottomRight() - QPointF(14, 14))

    def hit(self, point):
        return next((i for i, cell in self.cells.items() if cell.contains(point)), None)

    def relative(self, point):
        rect = self.print_rect
        return QPointF(clamp((point.x() - rect.x()) / rect.width(), 0, 1), clamp((point.y() - rect.y()) / rect.height(), 0, 1))

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.holding or not self.images:
            return
        self.motion.stop()
        self.start = point = event.position()
        self.offset = QPointF()
        self.pressed = self.hit(point)
        if self.review:
            if self.split and self.print_rect.adjusted(-15, 0, 15, 0).contains(point):
                self.drag = "split"
                self.mouseMoveEvent(event)
            return
        if self.view == "direct" and self.tone:
            band = self.band()
            if band.adjusted(-24, 0, 24, 0).contains(point):
                self.drag = "strip"
                self.offset = point - band.center()
            elif self.print_rect.contains(point):
                self.drag = "strip"
                self.sample.setX(self.relative(point).x())
                self.mouseMoveEvent(event)
        elif self.pressed is not None:
            self.select.emit(self.pressed)
        elif self.view == "loupe":
            target = self.target()
            if (point - target.bottomRight()).manhattanLength() < 16:
                self.drag = "resize"
                self.corner = target.topLeft()
            elif self.print_rect.contains(point):
                self.drag = "move"
                if target.contains(point):
                    self.offset = point - target.center()
                self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        point = event.position()
        if self.drag == "split":
            self.divider = clamp(self.relative(point).x(), 0.02, 0.98)
        elif self.drag == "strip":
            if (point - self.start).manhattanLength() >= 3:
                self.pressed = None
            self.sample.setY(clamp(self.relative(point - self.offset).y(), 0.17, 0.83))
        elif self.drag == "move":
            self.sample = self.relative(point - self.offset)
            self.sample = self.source().center()
        elif self.drag == "resize":
            origin = self.relative(self.corner)
            limit = min(1 - origin.x(), (1 - origin.y()) * SAMPLE_RATIO / self.ratio)
            delta = point - self.corner
            self.span = clamp(max(delta.x(), delta.y() * SAMPLE_RATIO) / self.print_rect.width(), min(0.08, limit), limit)
            self.sample = origin + QPointF(self.span / 2, self.span * self.ratio / SAMPLE_RATIO / 2)
        else:
            cursor = Qt.CursorShape.ArrowCursor
            if self.review and self.split and self.print_rect.contains(point):
                cursor = Qt.CursorShape.SplitHCursor
            elif self.hit(point) is not None:
                cursor = HAND
            elif not self.review and self.view == "loupe" and (point - self.target().bottomRight()).manhattanLength() < 16:
                cursor = Qt.CursorShape.SizeFDiagCursor
            elif not self.review and self.view == "loupe" and self.print_rect.contains(point):
                cursor = GRAB
            elif not self.review and self.tone and self.view == "direct" and self.print_rect.adjusted(-24, 0, 24, 0).contains(point):
                cursor = Qt.CursorShape.SizeVerCursor
            self.setCursor(cursor)
            return
        self.setCursor(CLOSED)
        self.update()

    def mouseReleaseEvent(self, event):
        if self.drag == "strip" and self.pressed is not None:
            self.sample.setX(self.relative(event.position()).x())
            self.select.emit(self.pressed)
        self.drag = None
        self.unsetCursor()

    def mouseDoubleClickEvent(self, event):
        if self.hit(event.position()) is not None:
            self.compare.emit()

    def step(self, dx, dy):
        if self.review:
            self.divider = clamp(self.divider + (dx or dy) * 0.025, 0.02, 0.98)
            self.update()
        elif self.grip.hasFocus() and not self.pack.isHidden():
            self.move_pack(QPointF(dx * 12, dy * 12))
        elif self.images:
            r, c = divmod(self.nearest, 5)
            self.select.emit(clamp(r + (dy if self.tone else -dy), 0, 4) * 5 + clamp(c + dx, 0, 4))

    def hint(self):
        if self.review:
            return tr("Drag the divider to compare prints. Choose Detail to see the area you sampled.")
        if self.view == "loupe":
            return tr("Move the box to sample a detail. Drag the lower right corner to resize it.")
        if self.view == "frames":
            return tr("Select a frame. Choose Loupe to compare the same detail in each print.")
        if self.tone:
            return tr("Drag the strip to a detail. Choose a density, then use the scale for contrast.")
        return tr("Drag across the filters. The inner ring makes smaller changes. The center is neutral.")
