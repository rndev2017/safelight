"""Movable print controls and a zoomable light table."""

from dataclasses import dataclass
from functools import partial

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics
from PyQt6.QtWidgets import QWidget

from negpy.kernel.system.i18n import tr
from safelight_app.controls import action_tip
from safelight_app.orientation import OrientationAction
from .scale import Adjustment, NumberEntry, Scale, Scope, signed
from .widgets import (
    BUTTON,
    CLOSED,
    GOLD,
    GRAB,
    INK,
    Grip,
    button,
    clamp,
    fit,
    font,
    image_rect,
    label,
    menu,
    painter,
    panel,
    pin,
    rule,
    show_menu,
    symbol,
    tool,
)


@dataclass
class Position:
    edge: str = "bottom"
    along: float = 0.5
    floating: QPointF | None = None
    folded: bool = False


class LightTable(QWidget):
    adjustment = pyqtSignal(str, str, object, bool)
    compare = pyqtSignal(str)
    turn = pyqtSignal(object)
    help_requested = pyqtSignal()
    crop_requested = pyqtSignal()

    def __init__(self, parent, proof, bw, position, ranges):
        super().__init__(parent)
        self.original = proof
        self.position = position
        self.level = 1.0
        self.offset = QPointF()
        self.pan = None
        self.setCursor(GRAB)
        self.fit_button = button("fit", tr("Fit"), self.center, text=True, size=32)
        self.fit_button.setStyleSheet(BUTTON + f"QPushButton {{background:{INK};padding:0 12px;font-size:12px}}")
        self.fit_button.setParent(self)
        self.flag = label(tr("Proof").upper(), f"background:{INK};font:12px Menlo;padding:7px 12px;border-radius:5px", self)
        self.flag.hide()
        self.box = panel(self)
        self.box.setCursor(Qt.CursorShape.ArrowCursor)
        self.grip = Grip(self.box, tr("Drag the toolbar or click to choose a side."))
        self.grip.dragged.connect(self.drag)
        self.grip.clicked.connect(self.sides)
        self.grip.released.connect(self.drop)
        self.anchor = None
        self.fold = self.child(button("collapse", tr("Collapse Tools"), self.toggle, "minus", size=28))
        self.mini = self.child(button("expand_tools", tr("Expand Tools"), self.toggle, "filters", size=48))
        self.mini.setIconSize(self.mini.iconSize() * 1.65)
        self.profile_vertical = None
        self.profile_title = ""
        self.mono = bw
        self.profile = self.child(tool("profile", tr("Profile"), partial(self.compare.emit, "profile"), "papers"))
        self.profile_name = label("", f"color:{GOLD};font-size:11px", self.profile)
        self.profile_name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.pages = {
            "print": (("density", "contrast"), ("shadow_density", "shadow_contrast"), ("highlight_density", "highlight_contrast")),
            "color": (("warmth", "tint", "color_intensity"), ("cyan", "tint", "warmth")),
            "finish": (("glow", "sharpen", "vignette"),),
        }
        self.groups = {"print": tr("Print"), "color": tr("Color"), "finish": tr("Finish")}
        if bw:
            del self.groups["color"]
            del self.pages["color"]
        self.scopes = {"print": Scope((tr("Overall"), tr("Shadows"), tr("Highlights")), tr("Choose which tones to adjust."), self.box)}
        if not bw:
            self.scopes["color"] = Scope((tr("Balance"), tr("Filters")), tr("Choose the color controls."), self.box)
        for group, scope in self.scopes.items():
            scope.setObjectName(group + "_scope")
            scope.currentChanged.connect(partial(self.change_scope, group))
        self.group = None
        self.last = {key: pages[0][0] for key, pages in self.pages.items()}
        self.buttons = [self.profile]
        for group, title in self.groups.items():
            key = {"color": "compare", "finish": "split"}.get(group)
            self.buttons.append(self.child(tool(group + "_tools", title, partial(self.open_group, group), group, key=key)))
        self.entry = NumberEntry(self.box)
        self.dials = {}
        for name, title, hint in (
            ("density", tr("Density"), tr("Higher values darken the print.")),
            ("contrast", tr("Contrast"), tr("Higher values increase contrast.")),
            ("shadow_density", tr("Shadow Density"), tr("Higher values darken the shadows.")),
            ("shadow_contrast", tr("Shadow Contrast"), tr("Higher values make differences between dark tones easier to see.")),
            ("highlight_density", tr("Highlight Density"), tr("Higher values darken the highlights.")),
            ("highlight_contrast", tr("Highlight Contrast"), tr("Higher values make differences between bright tones easier to see.")),
            ("warmth", tr("Warmth"), tr("Move from blue toward yellow.")),
            ("tint", tr("Tint"), tr("Move from green toward magenta.")),
            ("color_intensity", tr("Intensity"), tr("Higher values make colors stronger.")),
            ("cyan", tr("Cyan"), tr("Move from red toward cyan.")),
            ("glow", tr("Glow"), tr("Soften bright areas.")),
            ("sharpen", tr("Sharpen"), tr("Make edges clearer.")),
            ("vignette", tr("Vignette"), tr("Adjust the brightness at the edges.")),
        ):
            if bw and name in ("warmth", "tint", "color_intensity", "cyan"):
                continue
            dial = Adjustment(name, title, hint, ranges[name], self.box)
            self.dials[name] = dial
            dial.selected.connect(partial(self.activate, name))
            dial.edit_requested.connect(self.edit_value)
            dial.reset_requested.connect(self.reset)
            dial.valueChanged.connect(partial(self.adjust, dial))
            dial.sliderReleased.connect(lambda d=dial: self.adjust(d, d.value()))
        self.aliases = {"tint": tr("Magenta"), "warmth": tr("Yellow")}
        self.seams = (self.child(rule()), self.child(rule()))
        self.buttons.extend([self.seams[0], self.child(tool("strip", tr("Test Strip"), partial(self.compare.emit, "tone"), "strip", 75))])
        if not bw:
            self.buttons.append(self.child(tool("wheel", tr("Color Wheel"), partial(self.compare.emit, "color"), "ring", 90)))
        self.crop = self.child(button("crop", tr("Crop Frame"), self.crop_requested.emit, "crop"))
        self.rotate = self.child(button("orient", tr("Rotate and Flip"), self.transforms, "rotate"))
        self.buttons.extend(
            [
                self.child(tool("pick", tr("Pick Better"), partial(self.compare.emit, "pick"), "pick", 82)),
                self.seams[1],
                self.crop,
                self.rotate,
            ]
        )
        self.back = self.child(button("tools", tr("Back to Tools"), self.close_group, text=True, size=32))
        self.back.setStyleSheet(BUTTON + "QPushButton {font:20px Newsreader;padding:5px 0 0 20px}")
        # Only the title needs the Newsreader baseline offset.
        arrow = label("", parent=self.back)
        arrow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        arrow.setPixmap(symbol("back").pixmap(20, 20))
        arrow.setGeometry(3, 0, 20, self.back.height())
        self.info = self.child(button("info", tr("Help"), self.help_requested.emit, "info", size=26))
        self.line = self.child(rule())
        self.zero = self.child(button("zero", tr("Reset"), self.reset, "reset", size=26))
        self.scale = Scale(self.box)
        self.active = "density"
        self.scale.dial = self.dials[self.active]
        self.arrange()

    def child(self, widget):
        widget.setParent(self.box)
        return widget

    def set_profile(self, profile):
        self.mono = profile.mono
        self.profile_title = profile.title
        tip = tr("Print Profile") + " · " + profile.title
        action_tip(self.profile, tip, "profile")
        self.profile.setAccessibleName(tip)
        if self.mono and self.group == "color":
            self.close_group()
        self.arrange()

    def load(self, settings):
        for name, dial in self.dials.items():
            dial.load(getattr(settings, name))
        self.readout()

    def readout(self):
        for group, scope in self.scopes.items():
            current = self.pages[group][scope.currentIndex()]
            for i, names in enumerate(self.pages[group]):
                scope.set_edited(i, any(self.dials[name].changed for name in names if name not in current))
        dial = self.dials[self.active]
        self.scale.dial = dial
        self.scale.setAccessibleName(dial.accessibleName())
        self.scale.setAccessibleDescription(signed(dial.value()))
        self.scale.update()

    def adjust(self, dial, value):
        self.readout()
        # Returning to the starting mark preserves a comparison value between marks.
        if value == round(dial.original):
            value = dial.original
        self.adjustment.emit(dial.accessibleName(), dial.objectName(), value, not dial.isSliderDown())

    def reset(self):
        self.scale.commit_click()
        dial = self.dials[self.active]
        self.adjustment.emit(dial.accessibleName(), dial.objectName(), dial.default, True)

    def edit_value(self):
        self.scale.commit_click()
        self.entry.begin(self.dials[self.active])

    def names(self, group):
        index = self.scopes[group].currentIndex() if group in self.scopes else 0
        return self.pages[group][index]

    def change_scope(self, group, index):
        name = self.last[group]
        keys = self.pages[group][index]
        if name not in keys:
            name = keys[1] if group == "print" and name.endswith("contrast") else keys[0]
        self.last[group] = name
        if self.group == group:
            self.open_group(group)

    def activate(self, name):
        self.entry.finish()
        self.scale.commit_click()
        self.active = self.last[self.group] = name
        for key, dial in self.dials.items():
            dial.active = key == name
            dial.update()
        self.readout()
        self.scale.setFocus()

    def open_group(self, group):
        if group not in self.groups or (self.mono and group == "color"):
            return
        self.position.folded = False
        self.group = group
        self.back.setText(self.groups[group])
        filters = group == "color" and self.scopes[group].currentIndex() == 1
        for name in self.names(group):
            dial = self.dials[name]
            caption = self.aliases.get(name, dial.title) if filters else dial.title
            dial.setAccessibleName(caption)
            dial.caption = self.dials[name.split("_")[-1]].title if group == "print" else caption
        self.arrange()
        self.activate(self.last[group])

    def close_group(self):
        self.entry.finish()
        self.scale.commit_click()
        self.group = None
        self.arrange()

    def toggle(self):
        self.entry.finish()
        self.scale.commit_click()
        self.position.folded = not self.position.folded
        self.arrange()

    def transforms(self):
        popup = menu(self)
        for name, action, title in (
            ("left", OrientationAction.ROTATE_LEFT, tr("Rotate left")),
            ("right", OrientationAction.ROTATE_RIGHT, tr("Rotate right")),
            ("flip", OrientationAction.FLIP_HORIZONTAL, tr("Flip horizontal")),
            ("vertical", OrientationAction.FLIP_VERTICAL, tr("Flip vertical")),
        ):
            popup.addAction(symbol(name), title, partial(self.turn.emit, action))
        show_menu(popup, self.rotate)

    def sides(self):
        popup = menu(self)
        for name, title in (("top", tr("Top")), ("bottom", tr("Bottom")), ("left", tr("Left")), ("right", tr("Right"))):
            popup.addAction(title, partial(self.dock, name))
        show_menu(popup, self.grip)

    def dock(self, edge):
        self.position.edge = edge
        self.position.along = 0.5
        self.position.floating = None
        self.arrange()

    def drag(self, delta):
        if self.anchor is None:
            self.anchor = QPointF(self.grip.mapTo(self, self.grip.rect().center()))
        self.anchor += delta
        x, y = self.anchor.x(), self.anchor.y()
        w, h = self.width(), self.height()
        edges = {"left": x, "top": y, "right": w - x, "bottom": h - y}
        edge = min(edges, key=edges.__getitem__)
        self.position.edge = edge
        self.position.floating = self.anchor
        self.arrange()
        self.grip.setCursor(CLOSED)

    def drop(self):
        if self.anchor is None:
            return
        x, y = self.anchor.x(), self.anchor.y()
        w, h = self.width(), self.height()
        edge = self.position.edge
        if min(x, y, w - x, h - y) < 90:
            self.position.along = clamp(
                self.box.geometry().center().y() / h if edge in ("left", "right") else self.box.geometry().center().x() / w, 0, 1
            )
            self.position.floating = None
        self.anchor = None
        self.arrange()

    def arrange(self):
        state = self.position
        v = state.edge in ("left", "right")
        fine = self.group is not None and not state.folded
        self.mini.setVisible(state.folded)
        self.grip.setVisible(not state.folded)
        self.fold.setVisible(not state.folded)
        buttons = []
        for widget in self.buttons:
            allowed = not self.mono or widget.objectName() not in ("color_tools", "wheel")
            widget.setVisible(allowed and not fine and not state.folded)
            if allowed:
                buttons.append(widget)
        if self.profile_vertical != v:
            self.profile_vertical = v
            self.profile_name.setVisible(not v)
            self.profile.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextUnderIcon if v else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )
            self.profile.setFixedWidth(68 if v else 132)
            self.profile.setStyleSheet(
                BUTTON
                + ("QToolButton {font-size:12px;padding:0}" if v else "QToolButton {font-size:13px;padding:0 0 14px 5px;text-align:left}")
            )
            self.profile_name.setGeometry(33, 27, 94, 20)
        self.profile_name.setText(self.profile_name.fontMetrics().elidedText(self.profile_title, Qt.TextElideMode.ElideRight, 94))
        for widget in (self.line, self.info, self.zero, self.back, self.scale):
            widget.setVisible(fine)
        scope = self.scopes.get(self.group) if fine else None
        for widget in self.scopes.values():
            widget.setVisible(scope is widget)
        names = self.names(self.group) if fine else ()
        for name, dial in self.dials.items():
            dial.setVisible(name in names)
        if state.folded:
            self.box.resize(56, 56)
            self.mini.move(4, 4)
        elif fine:
            self.arrange_scale(v, scope, [self.dials[name] for name in names])
        else:
            items = [self.grip, *buttons, self.fold]
            for seam in self.seams:
                seam.setFixedSize(36, 1) if v else seam.setFixedSize(1, 28)
            tools = [item for item in buttons if item not in (*self.seams, self.crop, self.rotate)]
            height, breadth = 52, 68
            if v:
                fixed = sum(item.height() for item in items if item not in tools)
                gaps = 13 + 3 * len(items) + 12 * len(self.seams)
                height = min(height, (self.height() - 24 - fixed - gaps) // len(tools))
                breadth = max(item.width() for item in items) + 12
            for item in tools:
                item.setFixedHeight(height)
            pos = 8
            for item in items:
                if item in self.seams:
                    pos += 6
                if v:
                    item.move((breadth - item.width()) // 2, pos)
                    pos += item.height() + 3
                else:
                    item.move(pos, (breadth - item.height()) // 2)
                    pos += item.width() + 4
                if item in self.seams:
                    pos += 6
            self.box.resize(breadth, pos + 5) if v else self.box.resize(pos + 4, breadth)
        w, h = self.width(), self.height()
        bw, bh = self.box.width(), self.box.height()
        x, y = w * state.along - bw / 2, h * state.along - bh / 2
        if state.floating is not None:
            point = state.floating - QPointF(self.grip.geometry().center())
        elif v:
            point = QPointF(16 if state.edge == "left" else w - bw - 16, y)
        else:
            point = QPointF(x, 16 if state.edge == "top" else h - bh - 16)
        pin(self.box, point, QRectF(self.rect()).adjusted(12, 12, -12, -12))
        self.refresh()

    def arrange_scale(self, vertical, scope, rows):
        self.scale.vertical = vertical
        metrics = QFontMetrics(font(13))
        label = max(metrics.horizontalAdvance(row.caption) for row in rows)
        tabs = scope.sizeHint().width() if scope else 0
        back = self.back.fontMetrics().horizontalAdvance(self.back.text()) + 32
        if vertical:
            w = max(234, tabs + 20, back + 134, label + 160)
            top = 90 if scope else 54
            height = max(215, min(320, round(self.height() * 0.34)))
            self.box.resize(w, top + height + 10)
            if scope:
                scope.move((w - tabs) // 2, 43)
            width = w - 144
            stride = min(76, height // len(rows))
            row_height = 64
            self.scale.setGeometry(w - 126, top, 116, height)
        else:
            w = max(568, tabs + 2 * max(102, back + 38))
            self.box.resize(w, 151)
            if scope:
                scope.move((w - tabs) // 2, 7)
            top, height = 53, 86
            width = max(139, label + 66)
            stride, row_height = (36, 34) if len(rows) == 2 else (29, 27)
            self.scale.setGeometry(width + 24, top, w - width - 36, height)
        self.grip.move(7, 6)
        self.back.setGeometry(34, 6, back, 32)
        self.zero.move(w - 91, 9)
        self.info.move(w - 63, 9)
        self.fold.move(w - 36, 8)
        self.line.setFixedSize(w - 24, 1)
        self.line.move(12, top - 9)
        for i, row in enumerate(rows):
            row.vertical = vertical
            y = round(top + (height - row_height) / 2 + (i - (len(rows) - 1) / 2) * stride)
            row.setGeometry(11 if vertical else 12, y, width, row_height)
            row.update()
        if not self.entry.isHidden():
            row = self.entry.control
            self.entry.setGeometry(row.number_rect().translated(QPointF(row.pos())).toRect())
        self.scale.update()

    def space(self):
        area = QRectF(self.rect()).adjusted(26, 26, -26, -26)
        if self.position.floating is None:
            edge = self.position.edge
            n = self.box.width() + 8 if edge in ("left", "right") else self.box.height() + 8
            area.adjust(n if edge == "left" else 0, n if edge == "top" else 0, -n if edge == "right" else 0, -n if edge == "bottom" else 0)
        return area

    def show_photo(self, image):
        self.original = image
        self.refresh()

    def notice(self, message):
        toast = label(message, f"background:{INK};font-size:13px;padding:10px 15px;border-radius:9px", self)
        toast.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        toast.adjustSize()
        toast.move((self.width() - toast.width()) // 2, self.height() - toast.height() - 16)
        if toast.geometry().intersects(self.box.geometry()):
            toast.move(toast.x(), self.box.y() - toast.height() - 12)
        toast.show()
        QTimer.singleShot(2400, toast.deleteLater)

    def refresh(self):
        space = self.space()
        if space.isEmpty():
            return
        rect = fit(space, self.original.width() / self.original.height())
        rect.setSize(rect.size() * self.level)
        x = (space.width() + rect.width()) / 2 - min(64, space.width() / 2, rect.width() / 2)
        y = (space.height() + rect.height()) / 2 - min(64, space.height() / 2, rect.height() / 2)
        self.offset = QPointF(clamp(self.offset.x(), -x, x), clamp(self.offset.y(), -y, y))
        rect.moveCenter(space.center() + self.offset)
        self.area = rect
        self.fit_button.setVisible(self.level != 1 or not self.offset.isNull())
        self.fit_button.setText(f"{self.level:.2f}×   |   " + tr("Fit"))
        fit_x = self.width() - 134
        if self.box.geometry().intersects(QRectF(fit_x, 13, 121, 32).toRect()):
            fit_x = self.box.x() - 134
        self.fit_button.setGeometry(max(13, fit_x), 13, 121, 32)
        self.flag.adjustSize()
        self.flag.move(13, 13)
        self.update()

    def resizeEvent(self, event):
        self.arrange()

    def paintEvent(self, event):
        p = painter(self)
        p.fillRect(self.rect(), QColor("white"))
        p.drawPixmap(self.area, self.original, image_rect(self.original))

    def center(self):
        self.offset = QPointF()
        self.level = 1
        self.refresh()

    def zoom(self, point, level):
        new = clamp(level, 0.25, 8.0)
        ratio = new / self.level
        self.offset = self.offset * ratio + (point - self.space().center()) * (1 - ratio)
        self.level = new
        self.refresh()

    def wheelEvent(self, event):
        delta = event.pixelDelta() if not event.pixelDelta().isNull() else event.angleDelta() / 2
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
            self.zoom(event.position(), self.level * 1.1 ** clamp(delta.y() / 64, -4, 4))
        else:
            self.offset += QPointF(delta)
            self.refresh()

    def mouseDoubleClickEvent(self, event):
        self.pan = None
        self.center() if not self.fit_button.isHidden() else self.zoom(event.position(), 2)

    def mousePressEvent(self, event):
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            self.pan = event.position()
            self.setCursor(CLOSED)

    def mouseMoveEvent(self, event):
        if self.pan is not None:
            self.offset += event.position() - self.pan
            self.pan = event.position()
            self.refresh()

    def mouseReleaseEvent(self, event):
        self.pan = None
        self.setCursor(GRAB)
