"""Safelight's dark contact print preview and Mac print dialog."""

from functools import partial

from PIL.ImageQt import ImageQt
from PyQt6.QtCore import QEvent, QRectF, QSize, QSizeF, Qt, QThread
from PyQt6.QtGui import QColor, QIcon, QPageLayout, QPageSize, QPainter, QPen, QPixmap
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from negpy.desktop.view.styles import templates
from negpy.desktop.view.widgets.dialog_geometry import remember_dialog_geometry
from negpy.desktop.view.widgets.segmented_choice import SegmentedChoice
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.kernel.system.i18n import tr
from safelight_print import PAPERS, ContactPrint
from safelight_review import CENTER, EDGE, FOCUS, control, description, row, separator, symbol, text
from safelight_view import ART, INK, PAPER, RULE, SECONDARY


def paper_labels():
    return {
        "8x10": tr("8 × 10 in"),
        "letter": tr("US Letter") + " · " + tr("8½ × 11 in"),
        "a4": "A4 · " + tr("210 × 297 mm"),
        "standard": tr("9½ × 12 in"),
        "11x14": tr("11 × 14 in"),
    }


class PaperChoice(StepCombo):
    def _zone_at(self, pos):
        return "face"

    def paintEvent(self, event):
        QComboBox.paintEvent(self, event)


class FrameChoice(SegmentedChoice):
    def __init__(self, frames):
        super().__init__((("", tr("All")), ("", tr("Keepers"))), description("print_frames"))
        ready = [f for f in frames if "error" not in f]
        self.counts = (len(ready), sum(f["status"] == "keep" for f in ready))
        self.set_choice_enabled(1, bool(self.counts[1]))
        self.setFixedHeight(42)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(FOCUS if self._tab_focus else RULE)))
            p.setBrush(QColor("#212120"))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)
            for i, rect in enumerate(self._segments()):
                current = i == self.currentIndex()
                if current or self._hover == i and self.is_choice_enabled(i):
                    p.setPen(QPen(QColor("#786349" if current else RULE)))
                    p.setBrush(QColor("#3a332b" if current else "#302f2d"))
                    p.drawRoundedRect(rect.adjusted(4, 4, -4, -4), 6, 6)
                name = self.choice_text(i)
                num = str(self.counts[i])
                font = self.font()
                number_font = self.font()
                number_font.setFamily("Menlo")
                number_font.setPixelSize(font.pixelSize() - 2)
                p.setFont(number_font)
                num_width = p.fontMetrics().horizontalAdvance(num)
                p.setFont(font)
                name = p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, int(rect.width()) - num_width - 26)
                name_width = p.fontMetrics().horizontalAdvance(name)
                left = rect.center().x() - (name_width + 8 + num_width) / 2
                tint = SECONDARY if self.is_choice_enabled(i) else "#78746f"
                p.setPen(QColor(PAPER if current else tint))
                p.drawText(QRectF(left, 0, name_width + 1, self.height()), Qt.AlignmentFlag.AlignVCenter, name)
                p.setFont(number_font)
                p.setPen(QColor(FOCUS if current else tint))
                p.drawText(QRectF(left + name_width + 8, 0, num_width + 1, self.height()), Qt.AlignmentFlag.AlignVCenter, num)


def marks_toggle():
    name = description("print_marks")
    button = templates.labeled_toggle("", name, False, name)
    button.setFixedHeight(38)
    button.setStyleSheet(f"""
        QPushButton {{background:transparent;border:none;text-align:left;color:{PAPER};padding:0}}
        QPushButton:focus {{text-decoration:underline}}
    """)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    switch = QLabel()
    switch.setFixedSize(36, 21)
    switch.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    switch.setStyleSheet("background:transparent")
    box = row(button)
    box.addStretch()
    box.addWidget(switch)

    def update(checked):
        pix = QPixmap(72, 42)
        pix.setDevicePixelRatio(2)
        pix.fill(Qt.GlobalColor.transparent)
        with QPainter(pix) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(FOCUS if checked else "#514e49"))
            p.drawRoundedRect(QRectF(0, 0, 36, 21), 10.5, 10.5)
            p.setBrush(QColor(INK if checked else PAPER))
            p.drawEllipse(QRectF(18 if checked else 3, 3, 15, 15))
        switch.setPixmap(pix)

    button.toggled.connect(update)
    update(False)
    return button


class Preview(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setStyleSheet("""
            QScrollArea, QWidget {background:#232322;border:0}
            QScrollBar {background:#232322; margin:0}
            QScrollBar:vertical {width:7px}
            QScrollBar:horizontal {height:7px}
            QScrollBar::handle {background:#57544e;border-radius:3px;min-height:28px;min-width:28px}
            QScrollBar::add-line,QScrollBar::sub-line {width:0;height:0}
        """)
        self.picture = text("")
        self.picture.setAlignment(CENTER)
        self.picture.setWordWrap(True)
        self.setAlignment(CENTER)
        self.setWidget(self.picture)
        self.picture.installEventFilter(self)
        self.original = QPixmap()
        self.zoomed = False
        self.zoom = control("print_zoom", self.toggle)
        self.zoom.setIconSize(QSize(18, 18))
        self._set_label()

    def _set_label(self):
        label = description("print_fit" if self.zoomed else "print_zoom")
        self.zoom.setText(templates.icon_text(label))
        self.zoom.setToolTip(label)
        self.zoom.setAccessibleName(label)
        self.zoom.setIcon(QIcon(str(ART / "print" / ("fit.svg" if self.zoomed else "zoom.svg"))))
        self.zoom.setEnabled(not self.original.isNull())
        self.picture.setToolTip(label)
        self.picture.setCursor(Qt.CursorShape.PointingHandCursor if self.zoom.isEnabled() else Qt.CursorShape.ArrowCursor)

    def eventFilter(self, obj, event):
        if (
            obj is getattr(self, "picture", None)
            and event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self.toggle(event.position())
            return True
        return super().eventFilter(obj, event)

    def toggle(self, pos=None):
        if self.original.isNull():
            return
        x, y = (0.5, 0.5) if pos is None else (pos.x() / self.picture.width(), pos.y() / self.picture.height())
        self.zoomed = not self.zoomed
        self._set_label()
        self.fit()
        self.horizontalScrollBar().setValue(round(x * self.picture.width() - self.viewport().width() / 2))
        self.verticalScrollBar().setValue(round(y * self.picture.height() - self.viewport().height() / 2))

    def show_page(self, image=None, message=""):
        self.original = QPixmap.fromImage(image) if image is not None else QPixmap()
        self.picture.setText(message)
        self._set_label()
        self.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self):
        if self.original.isNull():
            self.picture.resize(self.viewport().size())
        elif self.zoomed:
            self.picture.setPixmap(self.original)
            self.picture.resize(self.original.size())
        else:
            size = self.viewport().size()
            ratio = self.devicePixelRatioF()
            scaled = self.original.scaled(size * ratio, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            scaled.setDevicePixelRatio(ratio)
            self.picture.setPixmap(scaled)
            self.picture.resize(scaled.deviceIndependentSize().toSize().boundedTo(size))


class RenderPage(QThread):
    def __init__(self, dialog, job, page, dpi):
        super().__init__(dialog)
        self.job, self.page, self.dpi = job, page, dpi
        self.image = None
        self.error = ""

    def run(self):
        try:
            self.image = ImageQt(self.job.render(self.page, dpi=self.dpi)).copy()
        except Exception as error:
            self.error = str(error) or type(error).__name__


class PrintDialog(QDialog):
    def __init__(self, parent, roll, proof, *, repo=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Print Sheet"))
        self.setMinimumSize(760, 580)
        self.resize(parent.size())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.contact = partial(ContactPrint, roll, proof)
        self.task = None
        self.painter = None
        self.page = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        header = QWidget()
        header.setFixedHeight(74)
        bar = row(header, 20)
        bar.setContentsMargins(18, 0, 28, 0)
        bar.addWidget(control("sheet", self.reject, glyph="back"))
        bar.addWidget(separator(True))
        title = text(roll["title"], f"font:31px 'Newsreader';padding-top:5px;color:{PAPER}")
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(title, 1)
        layout.addWidget(header)
        layout.addWidget(separator())
        body = row(gap=0)
        layout.addLayout(body, 1)
        body.addWidget(self._stage(), 1)
        body.addWidget(self._choices(roll))
        templates.pin_dialog_default(self.submit, scope=self)
        self.refresh()
        remember_dialog_geometry(self, repo, "safelight_print")

    def _stage(self):
        stage = QWidget()
        stage.setStyleSheet("QWidget {background:#232322}")
        box = QVBoxLayout(stage)
        box.setContentsMargins(22, 26, 22, 14)
        box.setSpacing(16)
        self.preview = Preview()
        box.addWidget(self.preview, 1)
        bar = row(gap=10)
        box.addLayout(bar)
        bar.addStretch()
        self.previous = symbol("print_prev", lambda: self.change_page(self.page - 1), "back", True)
        self.next = symbol("print_next", lambda: self.change_page(self.page + 1), "next", True)
        self.counter = text("", f"font-size:13px;color:{SECONDARY}")
        for item in (self.previous, self.counter, self.next, separator(True), self.preview.zoom):
            bar.addWidget(item)
        bar.addStretch()
        return stage

    def _choices(self, roll):
        card = QWidget()
        card.setObjectName("printControls")
        card.setStyleSheet(f"#printControls{{border-left:1px solid {RULE}}}")
        card.setFixedWidth(304)
        box = QVBoxLayout(card)
        box.setContentsMargins(24, 30, 24, 24)
        box.setSpacing(0)
        box.addWidget(text(tr("Print Sheet"), f"font:36px 'Newsreader';color:{PAPER}"))
        box.addSpacing(30)
        box.addWidget(text(description("print_frames")))
        box.addSpacing(10)
        self.frames = FrameChoice(roll["frames"])
        self.marks = marks_toggle()
        box.addWidget(self.frames)
        box.addSpacing(17)
        box.addWidget(self.marks)
        box.addSpacing(17)
        box.addWidget(separator())
        box.addSpacing(23)
        for key, value in ((tr("Film"), roll.get("film") or "—"), (tr("Format"), tr("35 mm"))):
            info = row()
            info.addWidget(text(key, f"color:{SECONDARY};font-size:13px"))
            info.addStretch()
            detail = text(value, "font-size:13px")
            detail.setToolTip(value)
            detail.setWordWrap(True)
            detail.setAlignment(Qt.AlignmentFlag.AlignRight)
            info.addWidget(detail)
            box.addLayout(info)
            box.addSpacing(12)
        box.addSpacing(20)
        box.addWidget(text(description("print_paper")))
        box.addSpacing(12)
        labels = paper_labels()
        self.sizes = PaperChoice.of([labels[paper] for paper in PAPERS], description("print_paper"), list(PAPERS))
        self.sizes.setItemDelegate(QStyledItemDelegate(self.sizes))
        self.sizes.setFixedHeight(40)
        self.sizes.setCurrentIndex(self.sizes.findData("standard"))
        self.sizes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sizes.setStyleSheet(f"""
            QComboBox {{padding:0 13px;border:1px solid {EDGE};border-radius:7px;background:#232321}}
            QComboBox:focus {{border-color:{FOCUS}}}
            QComboBox::drop-down {{border:none;width:38px}}
            QComboBox::down-arrow {{image:url("{(ART / "chevron.svg").as_posix()}");width:14px;height:14px}}
            QAbstractItemView {{background:#2c2b29;color:{PAPER};outline:none;border:1px solid {EDGE};padding:6px}}
            QAbstractItemView::item {{min-height:38px;padding:0 10px;border-radius:6px}}
            QAbstractItemView::item:selected {{background:#50473b}}
        """)
        box.addWidget(self.sizes)
        box.addSpacing(10)
        self.match = text("", f"font-size:13px;color:{SECONDARY}")
        self.warning = text(tr("Failed frames will not print."), f"color:{FOCUS}")
        for hint in (self.match, self.warning):
            hint.setWordWrap(True)
            box.addWidget(hint)
            box.addSpacing(10)
        box.addStretch()
        self.submit = control("print_submit", self.print_sheet, primary=True)
        self.submit.setFixedHeight(42)
        self.submit.setText(templates.icon_text(description("print_submit")))
        self.submit.setIcon(QIcon(str(ART / "print" / "print.svg")))
        box.addWidget(self.submit)
        self.sizes.currentIndexChanged.connect(self.refresh)
        self.frames.currentChanged.connect(self.refresh)
        self.marks.toggled.connect(self.refresh)
        return card

    def refresh(self):
        keepers = bool(self.frames.currentIndex())
        self.marks.setHidden(keepers)
        self.job = self.contact(paper=self.sizes.currentData(), keepers=keepers, marks=not keepers and self.marks.isChecked())
        self.warning.setVisible(bool(self.job.omitted))
        self.match.setText(tr("Select {size} in the print dialog.", size=self.sizes.currentText().split(" · ")[0]))
        self.change_page(0)

    def change_page(self, page):
        self.page = page
        self.counter.setText(tr("{done} of {total}", done=page + 1, total=self.job.pages) if self.job.pages else "")
        self.previous.setEnabled(page > 0)
        self.next.setEnabled(page + 1 < self.job.pages)
        for button in (self.previous, self.next):
            button.setVisible(self.job.pages > 1)
        self.submit.setEnabled(False)
        self.preview.show_page(message=tr("Preparing proofs") if self.job.pages else tr("No frames to print."))
        if self.task is None and self.job.pages:
            self._render(page, 150)

    def _render(self, page, dpi):
        self.task = RenderPage(self, self.job, page, dpi)
        self.task.finished.connect(self._rendered)
        self.task.start()

    def _rendered(self):
        if self.task is None:
            return
        task, self.task = self.task, None
        task.deleteLater()
        if self.painter:
            self._print_page(task)
        elif task.job is not self.job or task.page != self.page:
            if self.job.pages:
                self._render(self.page, 150)
        elif task.error:
            self.preview.show_page(message=tr("Preview failed: {error}", error=task.error))
        else:
            self.preview.show_page(task.image)
            self.submit.setEnabled(True)

    def done(self, result):
        if self.painter:
            return
        if self.task:
            self.task.finished.disconnect(self._rendered)
            self.task.wait()
            self.task = None
        super().done(result)

    def print_sheet(self):
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        if printer.outputFormat() == QPrinter.OutputFormat.PdfFormat or not printer.isValid():
            parent = self.parentWidget()
            export = self.job.pdf
            self.accept()
            parent.output("Contact-sheet.pdf", "pdf", export)
            return
        printer.setDocName(self.windowTitle())
        printer.setPageOrientation(QPageLayout.Orientation.Portrait)
        paper = self.job.paper
        printer.setPageSize(QPageSize(QSizeF(paper.width, paper.height), QPageSize.Unit.Millimeter, self.sizes.currentText()))
        dialog = QPrintDialog(printer, self)
        dialog.setMinMax(1, self.job.pages)
        dialog.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, self.job.pages > 1)
        accepted = dialog.exec()
        dialog.deleteLater()
        if accepted:
            self._start_print(printer)

    def _start_print(self, printer):
        self.printer = printer
        ranges = printer.pageRanges()
        pages = [i for i in range(self.job.pages) if ranges.isEmpty() or ranges.contains(i + 1)]
        if printer.printRange() == QPrinter.PrintRange.CurrentPage:
            pages = [self.page]
        if printer.pageOrder() == QPrinter.PageOrder.LastPageFirst:
            pages.reverse()
        if not pages:
            self.match.setText(tr("No frames to print."))
            return
        # The sheet includes its own margin. Keep only the margin that the printer requires.
        layout = printer.pageLayout()
        printer.setPageMargins(layout.minimumMargins(), layout.units())
        self.painter = QPainter()
        if not self.painter.begin(printer):
            self._finish_print(tr("Failed"))
            return
        self.setEnabled(False)
        self.pages = iter(pages)
        self.submit.setText(templates.icon_text(tr("Printing")))
        self._render(next(self.pages), 300)

    def _print_page(self, task):
        if task.error:
            self._finish_print(task.error)
            return
        # QPainter starts at the printable area's origin. The driver has already applied the margins.
        rect = QRectF(self.painter.viewport())
        area = QRectF(rect)
        area.setSize(QSizeF(task.image.size()).scaled(rect.size(), Qt.AspectRatioMode.KeepAspectRatio))
        area.moveCenter(rect.center())
        self.painter.fillRect(rect, Qt.GlobalColor.black)
        self.painter.drawImage(area, task.image)
        page = next(self.pages, None)
        if page is None:
            self._finish_print()
        elif not self.printer.newPage():
            self._finish_print(tr("Failed"))
        else:
            self._render(page, 300)

    def _finish_print(self, error=""):
        if self.painter.isActive():
            if error:
                self.printer.abort()
            if not self.painter.end() and not error:
                error = tr("Failed")
        self.painter = None
        self.printer = None
        self.submit.setText(templates.icon_text(description("print_submit")))
        self.setEnabled(True)
        if error:
            self.match.setText(tr("Error: {msg}", msg=error))
