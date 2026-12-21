"""Roll information and editable suggestions from the NegPy gear library."""

import re
from datetime import datetime

import qtawesome as qta

from PyQt6.QtCore import Qt, QRectF, QSize, QDate, QEvent, QSignalBlocker
from PyQt6.QtGui import QFont, QPainter, QPen, QColor, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QCalendarWidget,
    QComboBox,
    QCompleter,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyledItemDelegate,
    QStyle,
    QWidget,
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
from safelight_archive import PendingRoll
from safelight_view import ART, PAPER, SECONDARY, paper_button

NEGATIVES = (FilmColorType.COLOR_NEGATIVE, FilmColorType.BW_NEGATIVE)
MENU_STYLE = f"""
    QAbstractItemView {{font-size:{THEME.font_size_header}px;color:{PAPER};background:#31302e;selection-background-color:#50473b;selection-color:{PAPER};outline:none;border:1px solid #44413e}}
"""


def compact(name):
    return re.sub(r"[\W_]+", "", name.casefold())


def gear_index(library):
    cameras = {compact(c.resolved_display_name): c.resolved_display_name for c in library.cameras}
    films = {}
    for stock in library.film_stocks:
        for alias in (stock.resolved_display_name, stock.stock_name, stock.id.removeprefix("film-")):
            if alias:
                films[compact(alias)] = stock
    return cameras, films


def folder_info(name, library, *, index=None):
    """Only remove complete, recognized parts from the suggested title."""
    cameras, films = index or gear_index(library)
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
        super().__init__((("", tr("Color")), ("", tr("B&W"))), tr("Choose the type of negative."))
        self.setFixedHeight(48)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _segments(self):
        gap = THEME.space_lg
        width = (self.width() - gap) / 2
        return [
            QRectF(round(i * (width + gap)), 0, round((i + 1) * (width + gap)) - round(i * (width + gap)) - gap, self.height())
            for i in range(2)
        ]

    @staticmethod
    def sample(p, i, x, y):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#101010"))
        p.drawRoundedRect(QRectF(x, y, 30, 22), 3, 3)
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


class EdgeFocus(QFrame):
    def __init__(self, button):
        super().__init__(button)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(0, 1, 39, 28)
        self.setStyleSheet("background:transparent;border:2px solid #e6c698;border-radius:14px")
        self.hide()
        button.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.FocusIn:
            self.setVisible(event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason))
        elif event.type() in (QEvent.Type.FocusOut, QEvent.Type.MouseButtonPress):
            self.hide()
        return False


def edge_switch():
    switch = templates.labeled_toggle("", tr("Detect frame edges automatically"), True, "")
    switch.setFixedHeight(30)
    switch.setIconSize(QSize(34, 18))
    switch.setCursor(Qt.CursorShape.PointingHandCursor)
    switch.setStyleSheet(f"""
        QPushButton, QPushButton:hover, QPushButton:focus {{background:transparent; color:{PAPER}; text-align:left;
            text-decoration:none; padding:0 0 0 5px; border:0; font-size:{THEME.font_size_base}px}}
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
    EdgeFocus(switch)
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


class SuggestionRow(QStyledItemDelegate):
    """The editable combo and its separate completion popup share one row geometry."""

    def sizeHint(self, option, index):
        return QSize(option.fontMetrics.horizontalAdvance(index.data()) + 24, 34)

    def paint(self, painter, option, index):
        active = option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.fillRect(option.rect, QColor("#50473b" if active else "#31302e"))
        painter.setPen(QColor(PAPER))
        painter.setFont(option.font)
        rect = option.rect.adjusted(12, 0, -12, 0)
        value = option.fontMetrics.elidedText(index.data(), Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, value)
        painter.restore()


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
    box.views = (box.view(), box.completer().popup())
    for view in box.views:
        view.delegate = SuggestionRow(view)
        view.setItemDelegate(view.delegate)
        view.setStyleSheet(MENU_STYLE)
        view.setMouseTracking(True)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    box.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    box.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    box.setMaxVisibleItems(8)
    box.completer().setMaxVisibleItems(8)
    return box


class RollDialog(QDialog):
    def __init__(self, parent, path, roll, *, batch=None):
        super().__init__(parent)
        self.sources = dict(batch or {})
        self.drafts = {}
        self.folder = path
        self.setFixedWidth(854 if len(self.sources) > 1 else 590)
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
        self.index = gear_index(self.library)
        self.slides = {
            compact(s.resolved_display_name)
            for s in self.library.film_stocks
            if s.color_type in (FilmColorType.COLOR_SLIDE, FilmColorType.BW_SLIDE)
        }
        data = folder_info(path.name, self.library, index=self.index) if path else roll
        self.fallback = path.name if path else roll["title"]
        self.mode = int(data["bw"])
        self.stocks = ["", ""]
        self.stocks[self.mode] = data["film"]
        columns = QHBoxLayout(self)
        columns.setSpacing(0)
        columns.setContentsMargins(0, 0, 0, 0)
        if len(self.sources) > 1:
            self.build_sidebar()
            columns.addWidget(self.sidebar)
        body = QVBoxLayout()
        columns.addLayout(body, 1)
        body.setContentsMargins(31, 27, 31, 23)
        body.setSpacing(0)
        self.heading = title = QLabel(tr("Import a roll") if path else tr("Roll information"))
        title.setObjectName("title")
        title.setIndent(0)
        title.setFixedHeight(44)
        body.addWidget(title)
        body.addSpacing(4)
        if path:
            self.source = source = QLabel()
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
        footer.setSpacing(10)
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
        if len(self.sources) > 1:
            self.load_list()
            self.check_stock()
            self.fields["title"].textChanged.connect(self.refresh_item)
            self.fields["film"].currentTextChanged.connect(self.refresh_item)
            self.process.currentChanged.connect(self.refresh_item)
            self.rolls.currentRowChanged.connect(self.select_item)
        self.setFixedHeight(self.sizeHint().height())
        self.submit.setFocus()

    def build_sidebar(self):
        self.sidebar = QWidget()
        self.sidebar.setFixedWidth(264)
        self.sidebar.setObjectName("batch")
        self.sidebar.setStyleSheet(f"""
            QWidget#batch {{background:#191918;border-right:1px solid #44413e}}
            QLabel {{background:transparent;padding:8px 12px;font-weight:600}}
            QListWidget {{background:transparent;border:none;outline:none;color:{PAPER}}}
            QListWidget::item {{padding:10px 12px;border:1px solid transparent;border-radius:7px;margin:2px 0}}
            QListWidget::item:hover {{background:#262625}}
            QListWidget::item:selected {{background:#3a342c;border-color:#cdb491;color:{PAPER}}}
            QPushButton {{background:transparent;border:none;padding:0 12px;color:{PAPER}}}
            QPushButton:hover {{background:#343331}}
        """)
        layout = QVBoxLayout(self.sidebar)
        layout.setContentsMargins(14, 24, 14, 24)
        layout.setSpacing(6)
        self.total = QLabel()
        layout.addWidget(self.total)
        self.rolls = QListWidget()
        self.rolls.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rolls.setTextElideMode(Qt.TextElideMode.ElideRight)
        layout.addWidget(self.rolls, 1)
        self.remove = templates.labeled_action("", tr("Remove from Batch"), tr("Remove from Batch"))
        self.remove.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove.setFixedHeight(38)
        bind_safelight_actions({"safelight_remove_batch": (self.remove, self.remove_item)})
        layout.addWidget(self.remove)

    def load_list(self):
        self.heading.setText(tr("Import rolls") if len(self.sources) > 1 else tr("Import a roll"))
        self.total.setText(tr("{count} rolls", count=len(self.sources)))
        with QSignalBlocker(self.rolls):
            self.rolls.clear()
            for folder in self.sources:
                if folder not in self.drafts:
                    data = folder_info(folder.name, self.library, index=self.index)
                    data["crop"] = True
                    stocks = ["", ""]
                    stocks[int(data["bw"])] = data["film"]
                    self.drafts[folder] = (data, stocks)
                item = QListWidgetItem(self.rolls)
                item.setToolTip(str(folder))
                item.setData(Qt.ItemDataRole.UserRole, folder)
                self.set_caption(item, self.drafts[folder][0])
            self.rolls.setCurrentRow(0)

    def set_caption(self, item, data):
        folder = item.data(Qt.ItemDataRole.UserRole)
        title = data["title"] or folder.name
        kind = tr("B&W") if data["bw"] else tr("Color")
        count = tr("{count} frames", count=self.sources[folder])
        title = self.rolls.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, 188)
        if compact(data["film"]) in self.slides:
            kind = tr("Safelight cannot process slides yet.")
        item.setText(f"{title}\n{count} · {kind}")

    def refresh_item(self):
        if self.rolls.currentItem() is not None:
            self.set_caption(self.rolls.currentItem(), self.values())

    def select_item(self, index):
        if index < 0:
            return
        if self.folder in self.sources:
            self.drafts[self.folder] = (self.values(), self.stocks)
        self.folder = self.rolls.item(index).data(Qt.ItemDataRole.UserRole)
        self.fallback = self.folder.name
        self.source.setText(self.source.fontMetrics().elidedText(self.fallback, Qt.TextElideMode.ElideMiddle, 510))
        self.source.setToolTip(str(self.folder))
        data, self.stocks = self.drafts[self.folder]
        self.mode = int(data["bw"])
        with QSignalBlocker(self.process):
            self.process.setCurrentIndex(self.mode)
        self.stocks[self.mode] = data["film"]
        self.fill_film()
        for key in ("camera", "lens"):
            self.fields[key].setEditText(data[key])
        for key in ("title", "notes", "date"):
            value = data[key]
            if key == "date":
                date = QDate.fromString(value, Qt.DateFormat.ISODate)
                if date.isValid():
                    value = date.toString("MM/dd/yyyy")
            self.fields[key].setText(value)
        self.crop.setChecked(data["crop"])
        self.sync_crop(data["crop"])
        self.check_stock()
        self.refresh_item()

    def remove_item(self):
        if len(self.sources) <= 1:
            return
        del self.sources[self.folder]
        self.load_list()
        self.select_item(0)
        if len(self.sources) == 1:
            self.sidebar.hide()
            self.setFixedWidth(590)
            self.move(self.x() + 132, self.y())

    def pending_rolls(self):
        self.drafts[self.folder] = (self.values(), self.stocks)
        return [PendingRoll(folder, count, self.drafts[folder][0]) for folder, count in self.sources.items()]

    def sync_crop(self, checked):
        self.crop.setAccessibleDescription(tr("On") if checked else tr("Off"))

    def check_stock(self):
        name = compact(self.fields["film"].currentText())
        slide = name in self.slides or any(
            compact(data["film"]) in self.slides for p, (data, _) in self.drafts.items() if p != self.folder and p in self.sources
        )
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
