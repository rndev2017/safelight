"""Safelight archive and window controls."""

from pathlib import Path

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QRadialGradient
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QBoxLayout, QDialog, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from negpy.desktop.view.shortcut_registry import tooltip_with_shortcut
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


def quiet_button(text, tooltip):
    button = templates.labeled_action("", text, tooltip)
    button.setFixedHeight(38)
    button.setStyleSheet(f"""
        QPushButton {{color:{PAPER};background:transparent;padding:0 15px;border-radius:7px;font-weight:500}}
        QPushButton:hover {{background:#343331}}
        QPushButton:focus {{border:1px solid #cdb491}}
    """)
    return button


class SafelightDialog(QDialog):
    """A native window with a Safelight body and an optional fixed footer."""

    CONFIRM = 480
    FORM = 590
    LIST = 668
    BATCH = 854
    INSET = 30

    def __init__(self, parent, title, *, width=None, scroll=False, full_bleed=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        if width:
            self.setFixedWidth(width)
        self.setStyleSheet(f"""
            QDialog, QWidget#dialogBody {{background:#1e1e1d;color:{PAPER}}}
            QLabel {{background:transparent;color:{PAPER}}}
            QPlainTextEdit {{background:#282827;color:{PAPER};border:1px solid #44413e;border-radius:6px;padding:10px}}
            QPlainTextEdit:focus {{border-color:#a08b70}}
        """)
        self.columns = QHBoxLayout(self)
        self.columns.setContentsMargins(0, 0, 0, 0)
        self.columns.setSpacing(0)
        self.column = QVBoxLayout()
        self.column.setSpacing(0)
        self.columns.addLayout(self.column, 1)
        self.body = QVBoxLayout()
        self.body.setSpacing(0 if full_bleed else 14)
        if full_bleed:
            self.body.setContentsMargins(0, 0, 0, 0)
        else:
            self.body.setContentsMargins(self.INSET, 24, self.INSET, 20)
        self._footer = None
        self.scroller = None
        if scroll:
            content = QWidget()
            content.setObjectName("dialogBody")
            content.setLayout(self.body)
            self.scroller = QScrollArea()
            self.scroller.setWidgetResizable(True)
            self.scroller.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.scroller.setStyleSheet("QScrollArea {border:none;background:transparent}")
            self.scroller.setWidget(content)
            self.column.addWidget(self.scroller, 1)
        else:
            self.column.addLayout(self.body, 1)

    def fit(self):
        self.ensurePolished()
        if self.scroller is not None:
            height = self.body.totalHeightForWidth(self.width()) if self.body.hasHeightForWidth() else self.body.sizeHint().height()
            self.scroller.widget().setMinimumHeight(height)
            footer_height = self._footer.sizeHint().height() if self._footer is not None else 0
            available = self.screen().availableGeometry().height() - 72 - footer_height
            visible = min(height, max(100, available))
            self.scroller.setFixedHeight(visible)
            self.setFixedHeight(visible + footer_height)
        else:
            self.setFixedHeight(self.sizeHint().height())

    def footer(self, verb, *, cancel=True, safe_cancel=False, destructive=False, hint=None, secondary=None, cancel_tip=None, quiet=False):
        layout = QVBoxLayout()
        layout.setContentsMargins(self.INSET, 0, self.INSET, 22)
        layout.setSpacing(16)
        rule = QWidget()
        rule.setFixedHeight(1)
        rule.setStyleSheet("background:#393835")
        layout.addWidget(rule)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        layout.addLayout(actions)
        self._footer = layout
        self.column.addLayout(layout)
        if hint is not None:
            actions.addWidget(hint, 1 if secondary is not None else 0)
        if hint is None or secondary is None:
            actions.addStretch()
        if cancel:
            dismiss = quiet_button(tr("Cancel"), cancel_tip or tr("Cancel"))
            dismiss.clicked.connect(self.reject)
            actions.addWidget(dismiss)
        if secondary is not None:
            actions.addWidget(secondary)
        if destructive:
            action = templates.labeled_action("", verb, verb)
            action.setObjectName("delete_roll")
            action.setFixedHeight(38)
            action.setStyleSheet(f"""
                QPushButton {{background:transparent;color:{THEME.error_text};border:1px solid {THEME.error_text};
                    padding:0 15px;border-radius:7px;font-weight:600}}
                QPushButton:hover {{background:rgba(255,104,104,26)}}
                QPushButton:focus {{border:2px solid {THEME.error_text}}}
            """)
        elif quiet:
            action = quiet_button(verb, verb)
        else:
            action = paper_button(verb, verb, height=38)
            action.setObjectName("done")
            action.setStyleSheet(action.styleSheet() + "QPushButton {padding:0 15px;border-radius:7px}")
        actions.addWidget(action)
        if cancel and (safe_cancel or destructive):
            templates.pin_dialog_default(dismiss, scope=self)
            dismiss.setFocus()
        else:
            templates.pin_dialog_default(action, scope=self)
        return action


class SafelightAlert(SafelightDialog):
    def __init__(self, parent, title):
        super().__init__(parent, title, width=self.CONFIRM, scroll=True)
        self.body.setSpacing(12)

    def paragraph(self, message):
        label = QLabel(message)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setStyleSheet(f"color:{SECONDARY}")
        self.body.addWidget(label)

    def run(self, verb=None, *, safe_cancel=False, destructive=False):
        action = self.footer(verb or tr("Close"), cancel=bool(verb), safe_cancel=safe_cancel, destructive=destructive)
        action.clicked.connect(self.accept)
        self.fit()
        try:
            return self.exec()
        finally:
            self.deleteLater()

    @classmethod
    def warning(cls, parent, title, message):
        dialog = cls(parent, title)
        dialog.paragraph(message)
        dialog.run()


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
    def __init__(self, callback, subfolders):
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
        self.single = import_button(callback)
        self.subfolders = subfolders
        subfolders.setFixedHeight(42)
        subfolders.setToolTip(tooltip_with_shortcut(tr("Import each subfolder of scans as a separate roll."), "safelight_subfolders"))
        subfolders.setStyleSheet(f"""
            QPushButton {{background:transparent;color:{PAPER};font-weight:500;padding:0 14px;border-radius:6px}}
            QPushButton:hover {{background:#302f2d}}
            QPushButton:focus {{border:1px solid #cdb491}}
            QPushButton:disabled {{color:{THEME.text_muted}}}
        """)
        self.actions = QHBoxLayout()
        self.actions.addWidget(self.single, 0, Qt.AlignmentFlag.AlignLeft)
        self.actions.addWidget(subfolders, 0, Qt.AlignmentFlag.AlignLeft)
        col.addLayout(self.actions)
        col.setAlignment(self.actions, Qt.AlignmentFlag.AlignLeft)
        col.addStretch()
        layout.addWidget(Enlarger(), 47)

    def resizeEvent(self, event):
        inset = round(self.width() * 0.055)
        self.layout().setContentsMargins(inset, 0, inset, 0)
        available = (self.width() - 2 * inset) * 0.53
        stacked = self.window().width() <= 855 or self.single.sizeHint().width() + 10 + self.subfolders.sizeHint().width() > available
        self.actions.setDirection(QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight)
        self.actions.setSpacing(5 if stacked else 10)
        size = min(83, round(self.width() * 0.07))
        self.title.setStyleSheet(f"font-family:Newsreader;font-size:{size}px;color:{PAPER}")
        self.detail.setStyleSheet(f"font-size:{min(19, round(self.width() * 0.017))}px;color:{SECONDARY}")
        self.detail.setMaximumWidth(round(self.width() * 0.38))
        font = self.title.font()
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -size * 0.045)
        self.title.setFont(font)
