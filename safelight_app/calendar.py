"""The optional Date shot field in Safelight roll forms."""

from functools import partial
import re

import qtawesome as qta
from PyQt6.QtCore import QDate, QEvent, QLocale, QPoint, QSize, Qt
from PyQt6.QtGui import QIcon, QPainter, QValidator
from PyQt6.QtWidgets import QFrame, QLineEdit, QVBoxLayout

from negpy.desktop.view.keyboard_shortcuts import bind_safelight_actions
from negpy.desktop.view.styles import templates
from negpy.desktop.view.styles.theme import THEME
from negpy.kernel.system.i18n import language, tr
from safelight_view import ART, PAPER, SECONDARY
from .controls import CENTER, FOCUS, description, icon, paint_popup, row, separator, text

DISPLAY = "MM/dd/yyyy"
DAYS, MONTHS, YEARS = range(3)
KEY = Qt.Key


class DateFormat(QValidator):
    def validate(self, value, position):
        raw = value.strip()
        if not raw:
            return self.State.Acceptable, "", 0
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
            year, month, day = raw.split("-")
            return self.State.Acceptable, f"{month}/{day}/{year}", 10
        if not re.fullmatch(r"[0-9./-]+", raw):
            return self.State.Invalid, value, position
        parts = re.split(r"[./-]", raw)
        if len(parts) in (2, 3) and not parts[-1] and all(len(part) == 2 for part in parts[:-1]):
            return self.State.Acceptable, "/".join(parts), position
        if len(parts) == 3 and all(len(x) <= 2 for x in parts[:2]) and len(parts[2]) <= 4:
            if position == len(value) and all(parts):
                formatted = f"{parts[0]:0>2}/{parts[1]:0>2}/{parts[2]}"
                return self.State.Acceptable, formatted, len(formatted)
            if position < len(value):
                return self.State.Acceptable, "/".join(parts), position
        digits = "".join(parts)
        if len(digits) > 8:
            return self.State.Invalid, value, position
        count = sum(ch.isdigit() for ch in value[:position])
        formatted = "/".join(part for part in (digits[:2], digits[2:4], digits[4:]) if part)
        return self.State.Acceptable, formatted, count + (count > 2) + (count > 4)


class DateField(QLineEdit):
    def __init__(self, value):
        super().__init__()
        self.setPlaceholderText(tr("MM/DD/YYYY"))
        self.setToolTip(tr("Date shot"))
        self.set_date(value)
        self.setValidator(DateFormat(self))
        self.calendar = Calendar(self)
        self.trigger = self.addAction(qta.icon("fa5.calendar", color=PAPER), QLineEdit.ActionPosition.TrailingPosition)
        bind_safelight_actions({"safelight_calendar": (self.trigger, self.calendar.open)})

    def set_date(self, value):
        date = QDate.fromString(value, Qt.DateFormat.ISODate)
        self.setText(date.toString(DISPLAY) if date.isValid() else value)

    def stored_date(self):
        date = QDate.fromString(self.text().strip(), DISPLAY)
        return date.toString(Qt.DateFormat.ISODate) if date.isValid() else self.text().strip()

    def keyPressEvent(self, event):
        if event.key() == KEY.Key_Down:
            self.calendar.open(keyboard=True)
            return
        if not self.hasSelectedText():
            pos = self.cursorPosition()
            if event.text() in ("/", "-", "."):
                if self.text()[pos : pos + 1] == "/":
                    self.setCursorPosition(pos + 1)
                elif pos == len(self.text()) and pos and self.text().count("/") < 2:
                    last = self.text().split("/")[-1]
                    if last:
                        self.setSelection(pos - len(last), len(last))
                        self.insert(last.zfill(2) + "/")
                return
            if event.key() == KEY.Key_Backspace and pos >= 2 and self.text()[pos - 1] == "/":
                self.setSelection(pos - 2, 2)
            elif event.key() == KEY.Key_Delete and self.text()[pos : pos + 1] == "/":
                self.setSelection(pos, 2)
        super().keyPressEvent(event)


def _button(parent, caption="", height=34):
    button = templates.labeled_action("", caption, caption)
    button.setParent(parent)
    button.setAutoDefault(False)
    button.setFixedHeight(height)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setStyleSheet("")
    return button


class Calendar(QFrame):
    def __init__(self, field):
        super().__init__(field, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.field = field
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setObjectName("shotCalendar")
        self.setAccessibleName(tr("Date shot"))
        self.setFixedSize(308, 358)
        self.names = QLocale(language())
        self.first = self.names.firstDayOfWeek().value
        self.setStyleSheet(f"""
            QFrame#shotCalendar {{background:transparent;border:1px solid transparent}}
            QFrame#calendarGrid {{background:transparent}}
            QLabel {{background:transparent;color:{SECONDARY};font-size:{THEME.font_size_small}px}}
            QPushButton {{background:transparent;color:{PAPER};padding:0;border-radius:7px;
                border:1px solid transparent;font-size:{THEME.font_size_header}px}}
            QPushButton[near="true"] {{color:#aaa59d}}
            QPushButton:hover {{background:#50473b;color:{PAPER}}}
            QPushButton:checked {{background:#3a342c;border-color:{FOCUS};font-weight:600;color:{PAPER}}}
            QPushButton:focus {{border-color:{FOCUS}}}
            QPushButton#period {{font-weight:600;font-size:{THEME.font_size_header + 1}px;padding:0 8px}}
            QPushButton[footer="true"] {{font-size:{THEME.font_size_base}px;font-weight:500;padding:0 9px}}
            QPushButton#today {{color:#e1c398}}
            QLabel#todayMark {{background:{FOCUS};border-radius:2px}}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(0)
        nav = row()
        layout.addLayout(nav)
        self.prev, self.heading, self.next = (_button(self) for _ in range(3))
        for button, name in ((self.prev, "back"), (self.next, "next")):
            button.setIcon(icon(name))
            button.setIconSize(QSize(18, 18))
            button.setFixedWidth(34)
        self.heading.setObjectName("period")
        self.heading.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.heading.setIcon(QIcon(str(ART / "chevron.svg")))
        self.heading.setIconSize(QSize(12, 12))
        nav.addWidget(self.prev)
        nav.addStretch()
        nav.addWidget(self.heading)
        nav.addStretch()
        nav.addWidget(self.next)
        layout.addSpacing(6)
        self.grid = QFrame(self)
        self.grid.setObjectName("calendarGrid")
        layout.addWidget(self.grid, 1)
        self.weekdays = []
        for i in range(7):
            day = (self.first - 1 + i) % 7 + 1
            label = text(self.names.standaloneDayName(day, QLocale.FormatType.ShortFormat))
            label.setParent(self.grid)
            label.setAlignment(CENTER)
            label.setGeometry(1 + i * 40, 0, 40, 28)
            self.weekdays.append(label)
        self.cells = []
        for i in range(42):
            cell = _button(self.grid)
            cell.setCheckable(True)
            cell.clicked.connect(partial(self.choose, i))
            self.cells.append(cell)
        self.dot = text("")
        self.dot.setObjectName("todayMark")
        self.dot.setFixedSize(4, 4)
        self.dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.dot.setParent(self.grid)
        self.today_cell = None
        layout.addSpacing(8)
        line = separator()
        line.setStyleSheet("background:#4c4944")
        layout.addWidget(line)
        layout.addSpacing(8)
        footer = row()
        layout.addLayout(footer)
        self.clear = _button(self, tr("Clear Date"), 30)
        self.today = _button(self, tr("Today"), 30)
        self.today.setObjectName("today")
        for button in (self.today, self.clear):
            button.setProperty("footer", True)
        footer.addWidget(self.clear)
        footer.addStretch()
        footer.addWidget(self.today)
        bind_safelight_actions(
            {
                "safelight_date_previous": (self.prev, lambda: self.browse(-1)),
                "safelight_date_period": (self.heading, self.zoom),
                "safelight_date_next": (self.next, lambda: self.browse(1)),
                "safelight_date_today": (self.today, lambda: self.commit(QDate.currentDate())),
                "safelight_date_clear": (self.clear, lambda: self.commit(QDate())),
            }
        )
        self.prev.setAccessibleName(description("date_previous"))
        self.next.setAccessibleName(description("date_next"))
        for widget in (self, self.prev, self.next, self.heading, *self.cells, self.today, self.clear):
            widget.installEventFilter(self)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            paint_popup(painter, self.rect())

    def open(self, *, keyboard=False):
        self.field.setFocus()
        self.keyboard = keyboard
        self.selected = QDate.fromString(self.field.text(), DISPLAY)
        self.cursor_date = self.selected if self.selected.isValid() else QDate.currentDate()
        self.page = DAYS
        self.draw()
        area = self.field.screen().availableGeometry().adjusted(8, 8, -8, -8)
        pos = self.field.mapToGlobal(QPoint(self.field.width(), self.field.height()))
        x = pos.x() - self.width()
        y = pos.y() + 6
        if y + self.height() > area.bottom():
            y = pos.y() - self.field.height() - 6 - self.height()
        # Cocoa can offset the popup when it creates the native window.
        self.show()
        self.move(max(area.left(), min(x, area.right() - self.width() + 1)), max(area.top(), min(y, area.bottom() - self.height() + 1)))
        self.focus_grid()

    def focus_grid(self):
        # Pointer browsing leaves the outline on the selection until the first navigation key.
        target = self.active if self.keyboard else self
        target.setFocus(Qt.FocusReason.PopupFocusReason)

    def commit(self, value):
        self.field.setText(value.toString(DISPLAY))
        self.hide()
        self.field.setFocus()

    def zoom(self):
        self.page = (self.page + 1) % 3
        self.draw()

    def browse(self, direction):
        if self.page == DAYS:
            target = self.cursor_date.addMonths(direction)
        else:
            target = self.cursor_date.addYears(direction * (12 if self.page == YEARS else 1))
        self.select(target)

    def select(self, target):
        if 1 <= target.year() <= 9999:
            self.cursor_date = target
            self.draw()

    def choose(self, index):
        value = self.values[index]
        if self.page == DAYS:
            self.commit(value)
        else:
            self.page -= 1
            self.select(value)

    def draw(self):
        y, m = self.cursor_date.year(), self.cursor_date.month()
        for label in self.weekdays:
            label.setVisible(self.page == DAYS)
        if self.page == DAYS:
            title = self.names.toString(self.cursor_date, "MMMM yyyy")
            start = QDate(y, m, 1)
            start = start.addDays(-((start.dayOfWeek() - self.first) % 7))
            self.values = [start.addDays(i) for i in range(42)]
        elif self.page == MONTHS:
            title = str(y)
            self.values = [QDate(y, i, 1) for i in range(1, 13)]
        else:
            start = min(9988, max(1, y - y % 12))
            title = f"{start} – {start + 11}"
            self.values = [QDate(start + i, m, 1) for i in range(12)]
        self.heading.setText(title)
        self.heading.setAccessibleName(title)
        self.today_cell = None
        self.dot.hide()
        today = QDate.currentDate()
        for i, cell in enumerate(self.cells):
            if i >= len(self.values):
                cell.hide()
                continue
            date = self.values[i]
            day = self.page == DAYS
            if day:
                cell.setFixedSize(36, 34)
                cell.move(3 + 40 * (i % 7), 29 + 36 * (i // 7))
                caption = str(date.day())
                name = self.names.toString(date, QLocale.FormatType.LongFormat)
            else:
                cell.setFixedSize(86, 42)
                cell.move(4 + 94 * (i % 3), 9 + 61 * (i // 3))
                caption = (
                    str(date.year()) if self.page == YEARS else self.names.standaloneMonthName(date.month(), QLocale.FormatType.ShortFormat)
                )
                name = caption
            cell.setVisible(1 <= date.year() <= 9999)
            cell.setText(caption)
            cell.setAccessibleName(name)
            cell.setToolTip(name)
            near = day and date.month() != m
            if cell.property("near") != near:
                cell.setProperty("near", near)
                cell.style().unpolish(cell)
                cell.style().polish(cell)
            cell.setChecked(self.matches(self.selected, date))
            if self.matches(self.cursor_date, date):
                self.active = cell
                cell.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            else:
                cell.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            if day and date == today and not cell.isChecked():
                self.today_cell = cell
                self.dot.move(cell.x() + (cell.width() - self.dot.width()) // 2, cell.y() + cell.height() - self.dot.height())
                self.dot.setVisible(not cell.hasFocus())
                self.dot.raise_()
        if self.isVisible():
            self.focus_grid()

    def matches(self, value, date):
        if self.page == DAYS:
            return value == date
        return value.year() == date.year() and (self.page == YEARS or value.month() == date.month())

    def eventFilter(self, obj, event):
        if obj is self.today_cell and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.dot.setVisible(event.type() == QEvent.Type.FocusOut)
        if event.type() == QEvent.Type.MouseButtonPress:
            self.keyboard = False
        if event.type() != QEvent.Type.KeyPress:
            return False
        self.keyboard = True
        key = event.key()
        stride = 7 if self.page == DAYS else 3
        step = {KEY.Key_Left: -1, KEY.Key_Right: 1, KEY.Key_Up: -stride, KEY.Key_Down: stride}.get(key)
        if step:
            move = (self.cursor_date.addDays, self.cursor_date.addMonths, self.cursor_date.addYears)[self.page]
            self.select(move(step))
        elif key in (KEY.Key_PageUp, KEY.Key_PageDown):
            self.browse(-1 if key == KEY.Key_PageUp else 1)
        elif key in (KEY.Key_Enter, KEY.Key_Return) or (obj is self and key == KEY.Key_Space):
            (self.active if obj is self else obj).click()
        elif key == KEY.Key_Escape:
            self.hide()
            self.field.setFocus()
        else:
            return False
        return True
