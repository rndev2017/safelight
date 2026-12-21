"""Safelight archive and window controls."""

from pathlib import Path

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QRadialGradient
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from negpy.desktop.view.styles import templates
from negpy.desktop.view.styles.theme import THEME
from negpy.kernel.system.i18n import tr

ART = Path(__file__).resolve().parent / "media" / "safelight"
PAPER = "#f4ebdd"
INK = "#171717"
SECONDARY = "#bdb7ae"
RULE = "#363433"
ANNOTATION = "#ff593c"
FEEDBACK_SIZE = 44
FEEDBACK_INSET = 22


def feedback_button(parent):
    btn = templates.icon_button("fa5.comment-dots", "", FEEDBACK_SIZE)
    btn.setParent(parent)
    btn.setFixedHeight(FEEDBACK_SIZE)
    btn.setIconSize(QSize(21, 21))
    btn.setAccessibleName(tr("Feedback"))
    btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setStyleSheet(f"""
        QPushButton {{border-radius:{FEEDBACK_SIZE // 2}px;background:#2b2a28;border:1px solid {THEME.border_primary};padding:0}}
        QPushButton:hover {{background:{THEME.bg_card}}}
        QPushButton:focus {{border:1px solid {THEME.border_focus}}}
    """)
    return btn


def paper_button(text, tooltip, *, height=48):
    btn = templates.labeled_action("", text, tooltip, primary=True)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFixedHeight(height)
    btn.setStyleSheet(f"""
        QPushButton {{background:{PAPER}; color:{INK}; font-weight:600; padding:0 21px;border-radius:5px}}
        QPushButton:hover {{background:{THEME.mark_photo}}}
        QPushButton:focus {{border:2px solid {THEME.border_focus}}}
        QPushButton:disabled {{background:{THEME.bg_card};color:{THEME.text_muted}}}
    """)
    return btn


def import_button(callback):
    btn = paper_button(templates.icon_text(tr("Import Roll…")), tr("Choose a folder of scanned negatives."))
    btn.setIcon(QIcon(str(ART / "folder.svg")))
    btn.setIconSize(QSize(19, 17))
    btn.clicked.connect(callback)
    return btn


class Enlarger(QWidget):
    def __init__(self):
        super().__init__()
        self.svg = QSvgRenderer(str(ART / "enlarger.svg"))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            side = min(self.width(), self.height(), 420)
            glow = QRadialGradient(self.width() * 0.46, self.height() * 0.63, side * 0.5)
            glow.setColorAt(0, QColor(255, 221, 152, 27))
            glow.setColorAt(1, Qt.GlobalColor.transparent)
            painter.fillRect(self.rect(), glow)
            self.svg.render(painter, QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side))


class EmptyArchive(QWidget):
    def __init__(self, callback):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setSpacing(0)
        col = QVBoxLayout()
        layout.addLayout(col, 53)
        col.addStretch()
        self.title = QLabel(tr("Develop your first roll."))
        self.title.setWordWrap(True)
        self.title.setIndent(0)
        col.addWidget(self.title)
        col.addSpacing(THEME.space_2xl)
        self.detail = QLabel(
            tr("Choose a folder of scanned negatives. Safelight turns each frame into a positive so you can pick your keepers.")
        )
        self.detail.setWordWrap(True)
        self.detail.setIndent(0)
        col.addWidget(self.detail)
        col.addSpacing(2 * THEME.space_xl)
        col.addWidget(import_button(callback), 0, Qt.AlignmentFlag.AlignLeft)
        col.addStretch()
        layout.addWidget(Enlarger(), 47)

    def resizeEvent(self, event):
        inset = round(self.width() * 0.055)
        self.layout().setContentsMargins(inset, 0, inset, 0)
        size = min(83, round(self.width() * 0.07))
        self.title.setStyleSheet(f"font-family:Newsreader;font-size:{size}px;color:{PAPER}")
        self.detail.setStyleSheet(f"font-size:{min(19, round(self.width() * 0.017))}px;color:{SECONDARY}")
        self.detail.setMaximumWidth(round(self.width() * 0.38))
        font = self.title.font()
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -size * 0.045)
        self.title.setFont(font)
