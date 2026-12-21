"""Safelight review shortcut browser and shared keycap labels."""

from functools import partial
import re

import qtawesome as qta
from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from negpy.desktop.view.shortcut_registry import SAFELIGHT_ACTIONS, display_key, key_for
from negpy.desktop.view.styles import templates
from negpy.kernel.system.i18n import tr
from safelight_view import ART, PAPER, RULE, SECONDARY

_ALIASES = {
    "←": "left",
    "→": "right",
    "↑": "up",
    "↓": "down",
    "⌘": "command cmd",
    "⌥": "option alt",
    "Esc": "escape",
    "[": "bracket",
    "]": "bracket",
}


def keycaps(binding: str) -> tuple[str, ...]:
    """Split modifier chords while keeping each named key together."""
    label = display_key(binding).replace("⎋", "Esc")
    return tuple(re.findall(r"[⌥⌘⇧⌃]|[^⌥⌘⇧⌃+]+|\+$", label))


def _groups(sheet):
    review = [
        ("keep", tr("Keep frame")),
        ("reject", tr("Reject frame")),
        ("note", tr("Add or edit rejection note")),
        ("undo", tr("Undo decision")),
    ]
    navigation = [
        ("escape", tr("Exit selection or loupe") if sheet else tr("Return to contact sheet")),
        ("prev", tr("Previous frame")),
        ("next", tr("Next frame")),
    ]
    general = []
    if sheet:
        navigation.extend([("up", tr("Previous row")), ("down", tr("Next row"))])
        general.append(("all", tr("Select all visible frames")))
    navigation.append(("loupe", tr("Toggle loupe")))
    orientation = [
        ("left", tr("Rotate left")),
        ("right", tr("Rotate right")),
        ("flip", tr("Flip horizontally")),
        ("vertical", tr("Flip vertically")),
    ]
    general.extend([("feedback", tr("New feedback")), ("keys", tr("Show keyboard shortcuts"))])
    return [
        (tr("Review"), "check", review),
        (tr("Navigation"), "grid", navigation),
        (tr("Orientation"), "flip", orientation),
        (tr("General"), "more", general),
    ]


def _icon(name):
    return QIcon(str(ART / "review" / f"{name}.svg"))


def _button(caption, callback, glyph=""):
    if glyph:
        button = templates.header_button(_icon(glyph), caption)
        button.setFixedSize(34, 34)
        button.setIconSize(QSize(19, 19))
    else:
        button = templates.labeled_action("", caption, caption)
        button.setFixedHeight(38)
    button.setAutoDefault(False)
    button.setStyleSheet("")
    button.setAccessibleName(caption)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(lambda: callback())
    return button


class ShortcutBrowser(QDialog):
    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle(SAFELIGHT_ACTIONS["safelight_keys"].description)
        self.setFixedSize(680, 540)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(f"""
            QFrame#panel {{background:#1e1e1d;border:1px solid #44413e;border-radius:15px}}
            QWidget {{background:transparent}}
            QToolTip {{background:#2b2a28;color:{PAPER};border:1px solid #504d47;padding:6px 10px}}
            QLabel#heading {{color:{PAPER};font:32px 'Newsreader';padding-top:5px}}
            QPushButton {{border:1px solid transparent;border-radius:7px;padding:0;color:{SECONDARY}}}
            QPushButton:hover {{background:#302f2d;color:{PAPER}}}
            QPushButton:focus {{border-color:#cdb491}}
            QLineEdit {{border:1px solid #47443f;border-radius:9px;background:#292927;padding:0 8px;color:{PAPER}}}
            QLineEdit:focus {{border-color:#a08b70}}
            QFrame#categories {{background:#1a1a19;border-bottom-left-radius:14px;border-right:1px solid {RULE}}}
            QFrame#categories QPushButton {{text-align:left;padding:0 13px}}
            QFrame#categories QPushButton:checked {{background:#39332b;border-color:#705e46;color:{PAPER};font-weight:550}}
            QFrame#categories QPushButton:focus {{border-color:#cdb491}}
            QFrame#rule {{background:{RULE}}}
            QScrollArea {{border:1px solid transparent;border-bottom-right-radius:14px}}
            QScrollArea:focus {{border-color:#cdb491}}
            QScrollBar:vertical {{background:transparent;width:7px;margin:0}}
            QScrollBar::handle:vertical {{background:#595650;border-radius:3px;min-height:28px}}
            QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0}}
            QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {{background:transparent}}
            QLabel#category {{font:11px Menlo, monospace;letter-spacing:1px;color:#cdb491}}
            QLabel#keycap {{background:#302f2c;color:{PAPER};border:1px solid #524f49;border-radius:6px;padding:0 7px;font-size:13px}}
            QLabel#keycap[arrow=true] {{font-size:16px}}
            QPushButton#reset {{background:#242422;color:{PAPER};border-color:#47443f;padding:0 12px}}
            QPushButton#reset:focus {{border-color:#cdb491}}
        """)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        panel = QFrame()
        panel.setObjectName("panel")
        box.addWidget(panel)
        body = QVBoxLayout(panel)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(26, 21, 18, 14)
        heading = QLabel(self.windowTitle())
        heading.setObjectName("heading")
        heading.setIndent(0)
        heading.setFixedHeight(40)
        top.addWidget(heading, 1)
        top.addWidget(_button(tr("Close"), self.close, "x"))
        body.addLayout(top)
        search = QHBoxLayout()
        search.setContentsMargins(26, 0, 26, 20)
        self.query = QLineEdit()
        self.query.setObjectName("query")
        self.query.setPlaceholderText(tr("Search shortcuts"))
        self.query.setAccessibleName(self.query.placeholderText())
        self.query.setToolTip(self.query.placeholderText())
        self.query.setFixedHeight(42)
        self.query.addAction(qta.icon("fa5s.search", color=SECONDARY), QLineEdit.ActionPosition.LeadingPosition)
        self.clear = self.query.addAction(_icon("x"), QLineEdit.ActionPosition.TrailingPosition)
        self.clear.setText(tr("Clear Search"))
        self.clear.triggered.connect(self.clear_search)
        search.addWidget(self.query)
        body.addLayout(search)
        body.addWidget(self._rule())
        main = QHBoxLayout()
        main.setSpacing(0)
        body.addLayout(main, 1)
        nav = QFrame()
        nav.setObjectName("categories")
        side = QVBoxLayout(nav)
        side.setContentsMargins(12, 14, 12, 14)
        side.setSpacing(4)
        main.addWidget(nav)
        self.results = QScrollArea()
        self.results.setObjectName("results")
        self.results.setWidgetResizable(True)
        self.results.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        main.addWidget(self.results, 1)
        content = QWidget()
        groups = QVBoxLayout(content)
        groups.setContentsMargins(25, 17, 25, 23)
        groups.setSpacing(0)
        self.categories = []
        self.sections = []
        for name, glyph, commands in [(tr("All shortcuts"), "keys", []), *_groups(parent.mode == "Contact sheet")]:
            button = _button(templates.icon_text(name), partial(self.select, name))
            button.setCheckable(True)
            button.setIcon(_icon(glyph))
            button.setIconSize(QSize(17, 17))
            button.setAccessibleName(name)
            button.setChecked(True)
            button.ensurePolished()
            side.addWidget(button)
            self.categories.append((name, button))
            if commands:
                self._section(groups, name, commands)
        nav.setFixedWidth(max(186, side.sizeHint().width() + 8))
        side.addStretch()
        self.empty = QWidget()
        empty = QVBoxLayout(self.empty)
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.setSpacing(12)
        empty.addWidget(QLabel(tr("No matching shortcuts")))
        reset = _button(tr("Clear Search"), self.clear_search)
        reset.setObjectName("reset")
        empty.addWidget(reset, 0, Qt.AlignmentFlag.AlignHCenter)
        groups.addWidget(self.empty, 1)
        groups.addStretch()
        self.results.setWidget(content)
        self.query.textChanged.connect(lambda: self.filter())
        self.filter()
        self.query.setFocus()

    @staticmethod
    def _rule():
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        return rule

    def _section(self, groups, name, commands):
        divider = QWidget()
        lines = QVBoxLayout(divider)
        lines.setContentsMargins(0, 20, 0, 16)
        lines.addWidget(self._rule())
        groups.addWidget(divider)
        heading = QLabel(name.upper())
        heading.setObjectName("category")
        heading.setContentsMargins(0, 0, 0, 5)
        heading.setFixedHeight(23)
        groups.addWidget(heading)
        rows = []
        for action, caption in commands:
            keys = keycaps(key_for("safelight_" + action))
            if not keys:
                continue
            row = QWidget()
            row.setObjectName("command")
            row.setMinimumHeight(42)
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(5)
            label = QLabel(caption)
            label.setWordWrap(True)
            line.addWidget(label, 1)
            line.addSpacing(4)
            for key in keys:
                cap = QLabel(key)
                cap.setObjectName("keycap")
                cap.setProperty("arrow", key in "←→↑↓")
                cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
                cap.setMinimumWidth(29)
                cap.setFixedHeight(27)
                line.addWidget(cap)
            groups.addWidget(row)
            terms = " ".join([name, caption, *keys, "".join(keys), *(_ALIASES.get(k, "") for k in keys)]).casefold()
            rows.append((row, terms, {k.casefold() for k in keys}))
        self.sections.append((name, divider, heading, rows))

    def filter(self, category=None):
        query = self.query.text().strip().casefold()
        exact = len(query) == 1 and any(query in keys for _, _, _, rows in self.sections for _, _, keys in rows)
        self.clear.setVisible(bool(self.query.text()))
        for name, button in self.categories:
            button.setChecked(name == (category or self.categories[0][0]))
        found = False
        for name, divider, heading, rows in self.sections:
            show = False
            for row, terms, keys in rows:
                matches = query in keys if exact else all(word in terms for word in query.split())
                visible = matches and (not category or category == name)
                row.setVisible(visible)
                show |= visible
            divider.setVisible(found and show)
            heading.setVisible(show)
            found |= show
        self.empty.setVisible(not found)
        self.results.verticalScrollBar().setValue(0)

    def select(self, category):
        self.query.clear()
        self.filter(None if category == self.categories[0][0] else category)

    def clear_search(self):
        self.query.clear()
        self.query.setFocus()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.query.text():
            self.clear_search()
            return
        super().keyPressEvent(event)
