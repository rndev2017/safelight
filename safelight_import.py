"""Roll information and editable suggestions from the NegPy gear library."""

import re
from datetime import datetime

import qtawesome as qta

from PyQt6.QtCore import Qt, QRectF, QSize, QDate
from PyQt6.QtGui import QFont, QPainter, QPen, QColor, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QCalendarWidget,
    QComboBox,
    QCompleter,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QVBoxLayout,
)

from negpy.desktop.view.keyboard_shortcuts import bind_safelight_actions
from negpy.desktop.view.styles import templates
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.segmented_choice import SegmentedChoice
from negpy.features.metadata.gear_models import FilmColorType
from negpy.kernel.system.i18n import tr
from negpy.services.assets.gear import GearProfiles
from safelight_view import ART, PAPER, SECONDARY, paper_button

NEGATIVES = (FilmColorType.COLOR_NEGATIVE, FilmColorType.BW_NEGATIVE)
MENU_STYLE = f"""
    QAbstractItemView {{color:{PAPER};background:#31302e;selection-background-color:#50473b;selection-color:{PAPER};outline:none}}
    QAbstractItemView::item {{min-height:30px;padding:2px 8px}}
"""


def compact(name):
    return re.sub(r"[\W_]+", "", name.casefold())


def folder_info(name, library):
    """Only remove complete, recognized parts from the suggested title."""
    cameras = {compact(c.resolved_display_name): c.resolved_display_name for c in library.cameras}
    films = {}
    for stock in library.film_stocks:
        for alias in (stock.resolved_display_name, stock.stock_name, stock.id.removeprefix("film-")):
            if alias:
                films[compact(alias)] = stock
    fields = dict(camera="", film="", lens="", notes="", date="", bw=False)
    title = []
    for part in name.split("_"):
        key = compact(part)
        if not fields["date"] and re.fullmatch(r"\d{4}-?\d{2}-?\d{2}", part):
            try:
                fields["date"] = datetime.strptime(key, "%Y%m%d").date().isoformat()
                continue
            except ValueError:
                pass
        if key in cameras and not fields["camera"]:
            fields["camera"] = cameras[key]
        elif key in films and not fields["film"]:
            stock = films[key]
            fields["film"] = stock.resolved_display_name
            fields["bw"] = stock.color_type == FilmColorType.BW_NEGATIVE
        else:
            title.append(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", part))
    # A folder may put several gear names in one space-separated part.
    words = re.findall(r"[^\W_]+", name)
    for start in range(len(words)):
        for stop in range(min(start + 6, len(words)), start, -1):
            key = compact("".join(words[start:stop]))
            if not fields["camera"] and key in cameras:
                fields["camera"] = cameras[key]
            if not fields["film"] and key in films:
                fields["film"] = films[key].resolved_display_name
                fields["bw"] = films[key].color_type == FilmColorType.BW_NEGATIVE
    fields["title"] = " ".join(title).strip() or name
    return fields


class FilmChoice(SegmentedChoice):
    """Use the shared choice interactions with Safelight film samples."""

    def __init__(self):
        super().__init__((("", tr("Color")), ("", tr("B&W")), ("", tr("Slide"))), tr("Choose the type of negative."))
        self.setFixedHeight(48)
        self.set_choice_enabled(2, False)
        self.set_choice_tooltip(2, tr("Safelight cannot process slides yet."))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _segments(self):
        gap = THEME.space_lg
        width = (self.width() - gap * 2) / 3
        return [
            QRectF(round(i * (width + gap)), 0, round((i + 1) * (width + gap)) - round(i * (width + gap)) - gap, self.height())
            for i in range(3)
        ]

    @staticmethod
    def sample(p, i, x, y):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#d7d1c4" if i == 2 else "#101010"))
        p.drawRoundedRect(QRectF(x, y, 30, 22), 3, 3)
        if i == 2:
            for offset, height, color in ((4, 6, "#98baca"), (10, 4, "#58695d"), (14, 4, "#283638")):
                p.fillRect(x + 4, y + offset, 22, height, QColor(color))
        else:
            colors = ("#e6ae62", "#995339", "#4e322c") if i == 0 else ("#b4b4b4", "#606060", "#383838")
            for j, color in enumerate(colors):
                p.fillRect(x + 3 + 8 * j, y + 3, 8, 16, QColor(color))

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            font = self.font()
            font.setPixelSize(THEME.font_size_header)
            font.setWeight(QFont.Weight.Medium)
            p.setFont(font)
            for i, segment in enumerate(self._segments()):
                current = i == self.currentIndex()
                edge = "#cdb491" if current else "#847c70" if self._hover == i else "#44413e"
                p.setPen(QPen(QColor(edge), 1))
                p.setBrush(QColor("#3a342c" if current else "#262625"))
                p.drawRoundedRect(segment.adjusted(0.5, 0.5, -0.5, -0.5), 7, 7)
                if current and self._tab_focus:
                    p.setPen(QPen(QColor(PAPER), 1))
                    p.drawRoundedRect(segment.adjusted(3, 3, -3, -3), 5, 5)
                text = self.choice_text(i)
                x = round(segment.center().x() - (p.fontMetrics().horizontalAdvance(text) + 40) / 2)
                self.sample(p, i, x, 13)
                p.setPen(QColor(PAPER if self.is_choice_enabled(i) else SECONDARY))
                p.drawText(QRectF(x + 40, 0, segment.right() - x - 40, self.height()), Qt.AlignmentFlag.AlignVCenter, text)


def edge_switch():
    switch = templates.labeled_toggle("", tr("Detect frame edges automatically"), True, "")
    switch.setFixedHeight(30)
    switch.setIconSize(QSize(34, 18))
    switch.setCursor(Qt.CursorShape.PointingHandCursor)
    switch.setStyleSheet(f"""
        QPushButton {{background:transparent; color:{PAPER}; text-align:left; padding:0; border:0; font-size:{THEME.font_size_base}px}}
        QPushButton:focus {{color:white;text-decoration:underline}}
    """)
    icon = QIcon()
    for checked, state in ((True, QIcon.State.On), (False, QIcon.State.Off)):
        pixmap = QPixmap(68, 36)
        pixmap.setDevicePixelRatio(2)
        pixmap.fill(Qt.GlobalColor.transparent)
        with QPainter(pixmap) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(PAPER if checked else "#777571"))
            p.drawRoundedRect(QRectF(0, 0, 29, 18), 9, 9)
            p.setBrush(QColor("#222222"))
            p.drawEllipse(QRectF(14 if checked else 3, 3, 12, 12))
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active):
            icon.addPixmap(pixmap, mode, state)
    switch.setIcon(icon)
    return switch


def calendar_for(field):
    action = field.addAction(qta.icon("fa5.calendar", color=PAPER), QLineEdit.ActionPosition.TrailingPosition)
    action.setToolTip(tr("Date shot"))
    calendar = QCalendarWidget(field)
    calendar.setWindowFlags(Qt.WindowType.Popup)
    calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
    calendar.setStyleSheet(
        f"QCalendarWidget QWidget {{background:#282827;color:{PAPER}}} QCalendarWidget QAbstractItemView {{selection-background-color:#605342}}"
    )

    def open_calendar():
        date = QDate.fromString(field.text(), "MM/dd/yyyy")
        calendar.setSelectedDate(date if date.isValid() else QDate.currentDate())
        calendar.adjustSize()
        pos = field.mapToGlobal(field.rect().bottomRight())
        top = pos.y() + 4
        if top + calendar.height() > field.screen().availableGeometry().bottom():
            top = pos.y() - field.height() - calendar.height() - 4
        calendar.move(pos.x() - calendar.width(), top)
        calendar.show()

    def choose(date):
        field.setText(date.toString("MM/dd/yyyy"))
        calendar.hide()

    action.triggered.connect(open_calendar)
    calendar.clicked.connect(choose)
    calendar.activated.connect(choose)


def gear_field():
    box = QComboBox()
    box.setEditable(True)
    box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    box.setMinimumContentsLength(1)
    box.setStyleSheet(f"""
        QComboBox {{padding-right:0}} QComboBox::drop-down {{border:none;width:36px}}
        QComboBox::down-arrow {{image:url("{(ART / "chevron.svg").as_posix()}");width:14px;height:14px}}
        QComboBox QLineEdit {{padding:0;border:none;background:transparent}}
    """)
    box.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    # The completion popup is a separate window and does not inherit the dialog style.
    box.completer().popup().setStyleSheet(MENU_STYLE)
    box.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    box.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    box.setMaxVisibleItems(8)
    box.completer().setMaxVisibleItems(8)
    return box


class RollDialog(QDialog):
    def __init__(self, parent, path, roll):
        super().__init__(parent)
        self.setFixedWidth(590)
        self.setStyleSheet(f"""
            QDialog, QLabel {{background:#1e1e1d;color:{PAPER}}}
            QLabel {{font-size:{THEME.font_size_base}px;font-weight:500;color:#ddd8d0}}
            QLabel#title {{color:{PAPER};font:40px 'Newsreader';padding:4px 0 0}}
            QLabel#mono {{font:12px Menlo,monospace;color:{SECONDARY}}}
            QLineEdit,QComboBox {{font-size:15px;color:{PAPER};background:#282827;border:1px solid #44413e;border-radius:6px;padding:0 10px}}
            QLineEdit:focus,QComboBox:focus {{border-color:#a08b70}}
            {MENU_STYLE}
        """)
        self.setWindowTitle(tr("Import Roll") if path else tr("Roll Information"))
        self.library = GearProfiles.load_library()
        data = folder_info(path.name, self.library) if path else roll
        self.fallback = path.name if path else roll["title"]
        self.mode = int(data["bw"])
        self.stocks = ["", ""]
        self.stocks[self.mode] = data["film"]
        body = QVBoxLayout(self)
        body.setContentsMargins(31, 27, 31, 23)
        body.setSpacing(0)
        title = QLabel(tr("Import a roll") if path else tr("Roll information"))
        title.setObjectName("title")
        title.setIndent(0)
        title.setFixedHeight(44)
        body.addWidget(title)
        body.addSpacing(4)
        if path:
            source = QLabel()
            source.setTextFormat(Qt.TextFormat.PlainText)
            source.setText(source.fontMetrics().elidedText(path.name, Qt.TextElideMode.ElideMiddle, 510))
            source.setToolTip(path.name)
            source.setObjectName("mono")
            source.setFixedHeight(18)
            source.setIndent(0)
            body.addWidget(source)
            body.addSpacing(20)
            self.process = FilmChoice()
            self.process.setCurrentIndex(self.mode)
            self.process.currentChanged.connect(self.switch)
            body.addWidget(self.process)

        body.addSpacing(20)
        grid = QGridLayout()
        grid.setColumnStretch(0, 29)
        grid.setColumnStretch(1, 20)
        grid.setHorizontalSpacing(15)
        grid.setVerticalSpacing(15)
        body.addLayout(grid)
        self.fields = {}
        for key, text, row, column, span in (
            ("title", tr("Title"), 0, 0, 1),
            ("date", tr("Date shot"), 0, 1, 1),
            ("film", tr("Film stock"), 1, 0, 2),
            ("camera", tr("Camera"), 2, 0, 1),
            ("lens", tr("Lens"), 2, 1, 1),
            ("notes", tr("Notes"), 3, 0, 2),
        ):
            pair = QVBoxLayout()
            pair.setSpacing(6)
            label = QLabel(text)
            label.setFixedHeight(18)
            label.setIndent(0)
            pair.addWidget(label)
            if key in ("film", "camera", "lens"):
                field = gear_field()
                placeholder = {
                    "film": tr("Search or enter a film stock"),
                    "camera": tr("Search or enter a camera"),
                    "lens": tr("Search or enter a lens"),
                }[key]
                field.lineEdit().setPlaceholderText(placeholder)
                if key != "film":
                    items = self.library.cameras if key == "camera" else self.library.lenses
                    field.addItems(sorted({g.resolved_display_name for g in items}))
                    field.setCurrentIndex(-1)
                    field.setEditText(data[key])
                field.setToolTip(tr("Search or type a name"))
            else:
                field = QLineEdit(data[key])
                field.setToolTip(text)
                if key == "notes":
                    field.setPlaceholderText(tr("Optional"))
                if key == "date":
                    field.setPlaceholderText(tr("MM/DD/YYYY"))
                    date = QDate.fromString(data["date"], Qt.DateFormat.ISODate)
                    if date.isValid():
                        field.setText(date.toString("MM/dd/yyyy"))
                    calendar_for(field)
            field.setFixedHeight(40)
            field.setAccessibleName(text)
            label.setBuddy(field)
            self.fields[key] = field
            pair.addWidget(field)
            grid.addLayout(pair, row, column, 1, span)
        self.fill_film()
        if path:
            body.addSpacing(13)
            self.crop = edge_switch()
            body.addWidget(self.crop)
            bind_safelight_actions({"safelight_edges": (self.crop, self.sync_crop)})
            self.sync_crop(True)
        body.addSpacing(13)
        rule = QLabel()
        rule.setStyleSheet("background:#393835")
        rule.setFixedHeight(1)
        body.addWidget(rule)
        body.addSpacing(16)
        footer = QHBoxLayout()
        body.addLayout(footer)
        footer.addStretch()
        cancel = templates.labeled_action("", tr("Cancel"), tr("Cancel"))
        cancel.setStyleSheet(
            f"QPushButton {{color:{PAPER};background:transparent;font-weight:500;padding:0 15px}} QPushButton:hover {{background:#343331}}"
        )
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.submit = paper_button(tr("Prepare Proofs") if path else tr("Save"), tr("Save"), height=38)
        footer.addWidget(self.submit)
        templates.pin_dialog_default(self.submit, scope=self)
        if path:
            bind_safelight_actions({"safelight_prepare": (self.submit, self.accept)})
            self.fields["film"].currentTextChanged.connect(self.check_stock)
            self.check_stock()
        else:
            self.submit.clicked.connect(self.accept)
        self.submit.setStyleSheet(
            self.submit.styleSheet() + "QPushButton {padding:0 15px;border-radius:7px} QPushButton:focus {border:1px solid #ddcbb0}"
        )
        self.submit.setFocus()

    def sync_crop(self, checked):
        self.crop.setAccessibleDescription(tr("On") if checked else tr("Off"))

    def check_stock(self):
        name = compact(self.fields["film"].currentText())
        stock = next((s for s in self.library.film_stocks if compact(s.resolved_display_name) == name), None)
        slide = stock and stock.color_type in (FilmColorType.COLOR_SLIDE, FilmColorType.BW_SLIDE)
        self.submit.setEnabled(not slide)
        self.submit.setToolTip(tr("Safelight cannot process slides yet.") if slide else tr("Prepare the proofs for this roll."))

    def fill_film(self):
        box = self.fields["film"]
        box.clear()
        box.addItems(sorted({s.resolved_display_name for s in self.library.film_stocks if s.color_type == NEGATIVES[self.mode]}))
        box.setCurrentIndex(-1)
        box.setEditText(self.stocks[self.mode])

    def switch(self, mode):
        self.stocks[self.mode] = self.fields["film"].currentText()
        self.mode = mode
        self.fill_film()

    def values(self):
        result = {
            key: (field.currentText() if isinstance(field, QComboBox) else field.text()).strip() for key, field in self.fields.items()
        }
        result["title"] = result["title"] or self.fallback
        date = QDate.fromString(result["date"], "MM/dd/yyyy")
        if date.isValid():
            result["date"] = date.toString(Qt.DateFormat.ISODate)
        if hasattr(self, "process"):
            result.update(bw=bool(self.mode), crop=self.crop.isChecked())
        return result
