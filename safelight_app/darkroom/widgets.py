"""Shared controls for the white print table."""

from PyQt6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter
from PyQt6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QToolButton, QWidget

from negpy.desktop.view.styles import templates
from safelight_app.controls import ReviewMenu, action_tip
from safelight_view import ART, INK, PAPER, SECONDARY as SECONDARY

GOLD = "#d0b38b"
CHECKED = "#39342d"
EDGE = "#79664e"
CENTER = Qt.AlignmentFlag.AlignCenter
CLEAR = Qt.PenStyle.NoPen
HAND = Qt.CursorShape.PointingHandCursor
GRAB = Qt.CursorShape.OpenHandCursor
CLOSED = Qt.CursorShape.ClosedHandCursor


def clamp(x, low, high):
    return min(max(x, low), high)


def fit(bounds, ratio):
    width = min(bounds.width(), bounds.height() * ratio)
    area = QRectF(0, 0, width, width / ratio)
    area.moveCenter(bounds.center())
    return area


def font(size, family=""):
    result = QFont(family) if family else QFont()
    result.setPixelSize(size)
    return result


def painter(widget):
    p = QPainter(widget)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    return p


def image_rect(image):
    return QRectF(image.rect())


def photo(raw):
    from PyQt6.QtGui import QImage, QPixmap

    image = QPixmap.fromImage(raw) if isinstance(raw, QImage) else QPixmap()
    if not isinstance(raw, QImage):
        image.loadFromData(raw)
    if image.isNull():
        raise ValueError("Invalid print preview")
    return image


def symbol(name):
    path = ART / "darkroom" / (name + ".svg")
    if not path.exists():
        path = ART / "review" / (name + ".svg")
    return QIcon(str(path))


def row(widget=None, margin=0, gap=4):
    layout = QHBoxLayout(widget)
    layout.setContentsMargins(margin, 0, margin, 0)
    layout.setSpacing(gap)
    return layout


def label(text, style="", parent=None):
    view = QLabel(text, parent)
    view.setTextFormat(Qt.TextFormat.PlainText)
    view.setStyleSheet(f"background:transparent; border:0; color:{PAPER}; {style}")
    return view


def rule():
    line = QFrame()
    line.setFixedSize(1, 26)
    line.setStyleSheet("background:rgba(244,235,221,44); border:0")
    return line


BUTTON = f"""
    QPushButton, QToolButton {{
        background: transparent; border:1px solid transparent; color:{PAPER};
        border-radius:6px; padding:0 5px; font-size:14px
    }}
    QPushButton:hover, QToolButton:hover {{ background:rgba(255,255,255,16) }}
    QPushButton:checked, QToolButton:checked {{background:{CHECKED};border-color:{EDGE}}}
    QPushButton:focus, QToolButton:focus {{border-color:{GOLD}}}
    QPushButton:disabled, QToolButton:disabled {{color:#a39e97}}
"""


def button(name, title, action, icon="", *, text=False, check=False, size=36, key=None):
    b = templates.labeled_action("", title if text else "", title)
    action_tip(b, title, key or name)
    b.setObjectName(name)
    b.setAccessibleName(title)
    b.setCheckable(check)
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    b.setCursor(HAND)
    b.setStyleSheet(BUTTON)
    if icon:
        b.setIcon(symbol(icon))
        b.setIconSize(QSize(20, 20))
    b.setFixedHeight(size)
    if not text:
        b.setFixedWidth(size)
    b.clicked.connect(lambda: action())
    return b


def tool(name, title, action, icon, width=58, *, check=False, key=None):
    b = QToolButton()
    b.setObjectName(name)
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
    b.setText(title)
    b.setAccessibleName(title)
    action_tip(b, title, key or name)
    b.setCheckable(check)
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    b.setIcon(symbol(icon))
    b.setIconSize(QSize(21, 21))
    b.setStyleSheet(BUTTON + "QToolButton {padding:2px 0;font-size:12px}")
    b.setFixedSize(max(width, b.fontMetrics().horizontalAdvance(title) + 12), 52)
    b.setCursor(HAND)
    b.clicked.connect(lambda: action())
    return b


def panel(parent):
    view = QFrame(parent)
    view.setObjectName("enlarger")
    view.setStyleSheet(f"""
        QFrame#enlarger {{
            background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #302f2d,stop:1 #262523);
            border:1px solid {INK};border-radius:14px;
        }}
    """)
    shadow = QGraphicsDropShadowEffect(view)
    shadow.setBlurRadius(28)
    shadow.setOffset(0, 7)
    shadow.setColor(QColor(0, 0, 0, 56))
    view.setGraphicsEffect(shadow)
    return view


def menu(parent):
    popup = ReviewMenu(parent)
    popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    return popup


def show_menu(popup, anchor, *, align_right=False):
    size = popup.sizeHint()
    x = anchor.width() - size.width() if align_right else 0
    start = anchor.mapToGlobal(QPoint(x, anchor.height() + 6))
    space = anchor.screen().availableGeometry()
    if start.y() + size.height() > space.bottom():
        start.setY(start.y() - size.height() - anchor.height() - 12)
    start.setX(max(space.left(), min(start.x(), space.right() - size.width())))
    popup.popup(start)


def pin(widget, point, bounds):
    widget.move(
        round(clamp(point.x(), bounds.left(), bounds.right() - widget.width())),
        round(clamp(point.y(), bounds.top(), bounds.bottom() - widget.height())),
    )


class Grip(QWidget):
    clicked = pyqtSignal()
    dragged = pyqtSignal(QPointF)
    released = pyqtSignal()

    def __init__(self, parent, title):
        super().__init__(parent)
        self.setFixedSize(26, 32)
        self.setCursor(GRAB)
        self.setToolTip(title)
        self.setAccessibleName(title)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.start = None
        self.dragging = False
        self.icon = symbol("grip")

    def paintEvent(self, event):
        p = painter(self)
        if self.hasFocus():
            p.setPen(QColor(GOLD))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 5, 5)
        self.icon.paint(p, self.rect().adjusted(3, 6, -3, -6))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = event.globalPosition()
            self.setCursor(CLOSED)

    def mouseMoveEvent(self, event):
        if self.start is None:
            return
        delta = event.globalPosition() - self.start
        if self.dragging or delta.manhattanLength() >= 4:
            self.dragging = True
            self.dragged.emit(delta)
            self.start = event.globalPosition()

    def mouseReleaseEvent(self, event):
        if self.start is None:
            return
        self.start = None
        self.setCursor(GRAB)
        if self.dragging:
            self.dragging = False
            self.released.emit()
        else:
            self.clicked.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)
