"""Pick Better keeps each round local until the photographer applies the choices."""

from functools import partial

from PyQt6.QtCore import QEvent, QSize, Qt
from PyQt6.QtWidgets import QFrame, QGridLayout, QPushButton, QStackedLayout, QVBoxLayout, QWidget

from negpy.desktop.view.keyboard_shortcuts import bind_safelight_actions, safelight_shortcut
from negpy.desktop.view.styles import templates
from negpy.desktop.view.styles.theme import THEME
from negpy.features.pickbetter.logic import effective_order
from negpy.features.pickbetter.models import PICK_PARAMS, Phase
from negpy.kernel.system.i18n import tr
from safelight_engine import print_base
from safelight_view import INK, PAPER, SECONDARY, SafelightDialog, quiet_button

from .comparisons import PickBetter
from .controls import FOCUS, action_tip, description, icon, key
from .darkroom.widgets import CENTER, HAND, label, photo, row
from .live_preview import LivePreview
from .previews import PreviewQueue, preview_key
from .roll import FrameData

EDGE = 580


def _prompt(progress):
    param = PICK_PARAMS[effective_order(progress)[progress.param_index]]
    headings = {
        "grade": (tr("Compare contrast"), tr("Refine contrast")),
        "density": (tr("Compare brightness"), tr("Refine brightness")),
        "temperature": (tr("Compare warmth"), tr("Refine warmth")),
    }
    return headings[param.field][progress.phase == Phase.REFINE]


def _print_button(title, size):
    button = templates.labeled_toggle("", "", False, title)
    button.setAccessibleName(title)
    button.setCursor(HAND)
    button.setFixedSize(size + QSize(16, 50))
    button.setStyleSheet(f"""
        QPushButton {{background:{INK};border:2px solid transparent;padding:0;border-radius:7px}}
        QPushButton:hover {{border-color:#504c48}}
        QPushButton:checked {{background:#3a342c;border-color:{FOCUS}}}
    """)
    grid = QGridLayout(button)
    grid.setContentsMargins(8, 8, 8, 8)
    grid.setSpacing(10)
    preview = label("")
    preview.setFixedSize(size)
    preview.setAlignment(CENTER)
    caption = label(title, "font-weight:500")
    caption.setAlignment(CENTER)
    caption.setFixedSize(size.width(), 24)
    check = label("", parent=caption)
    check.setGeometry(size.width() - 26, 2, 19, 19)
    check.setPixmap(icon("check").pixmap(19, 19))
    check.setVisible(False)
    button.toggled.connect(check.setVisible)
    grid.addWidget(preview, 0, 0)
    grid.addWidget(caption, 1, 0)
    return button, preview


class _PickDialog(SafelightDialog):
    def __init__(self, parent, frame, saved, live):
        super().__init__(parent, tr("Pick Better"))
        self.frame = frame
        self.live = live
        self.picker = PickBetter(frame, saved)
        # Retry must render a fresh batch even if the previous images did not decode.
        self.queue = PreviewQueue(self, pool=live.pool, budget=0)
        self.selected = None
        self.retry = False
        available = self.screen().availableGeometry()
        self.setFixedWidth(min(1160, available.width() - 44))
        self.body.setSpacing(18)
        heading = row()
        self.prompt = label("", f"font-size:{THEME.font_size_title}px;font-weight:600")
        self.counter = label("", f"color:{FOCUS};font:{THEME.font_size_small}px Menlo,monospace")
        heading.addWidget(self.prompt, 1)
        heading.addWidget(self.counter)
        self.body.addLayout(heading)

        self.stack = QStackedLayout()
        self.body.addLayout(self.stack)
        sheet = QWidget()
        sheet.setStyleSheet("background:transparent")
        self.stack.addWidget(sheet)
        strip = row(sheet, gap=8)
        width = (self.width() - 2 * self.INSET - 2 * strip.spacing()) // 3 - 24
        size = QSize(width, min(round(width * 2 / 3), available.height() - 270))
        self.buttons = []
        self.previews = []
        for index, (title, action) in enumerate(((tr("A"), "pick_a"), (tr("Current"), "pick_current"), (tr("B"), "pick_b"))):
            button, preview = _print_button(title, size)
            bind_safelight_actions({"safelight_" + action: (button, partial(self.select_print, index))})
            mat = QFrame()
            mat.setObjectName("pickMat")
            mat.setFixedSize(button.size() + QSize(8, 8))
            mat.setStyleSheet("QFrame#pickMat {border:2px solid transparent;border-radius:11px}")
            border = QVBoxLayout(mat)
            border.setContentsMargins(2, 2, 2, 2)
            border.addWidget(button)
            strip.addWidget(mat)
            self.buttons.append(button)
            self.previews.append(preview)

        self.loading = label(tr("Preparing previews…"))
        self.loading.setAlignment(CENTER)
        self.stack.addWidget(self.loading)
        self.problem = QWidget()
        self.problem.setStyleSheet("background:transparent")
        message = QVBoxLayout(self.problem)
        message.setAlignment(CENTER)
        image = label("")
        image.setPixmap(icon("image").pixmap(40, 40))
        message.addWidget(image, alignment=CENTER)
        message.addWidget(label(tr("Could not load the previews."), "font-weight:600"), alignment=CENTER)
        message.addWidget(label(tr("Try again to continue this round."), f"color:{SECONDARY}"), alignment=CENTER)
        self.stack.addWidget(self.problem)

        self.hint = label("", f"color:{SECONDARY};font-size:{THEME.font_size_base}px")
        self.hint.setWordWrap(True)
        self.hint.setMinimumWidth(0)
        self.hint.setFixedHeight(self.hint.fontMetrics().lineSpacing() * 2 + 4)
        self.skip = quiet_button(tr("Skip"), tr("Keep the current print for this round."))
        bind_safelight_actions({"safelight_skip": (self.skip, lambda: self.advance(1))})
        action_tip(self.skip, tr("Keep the current print for this round."), "skip")
        self.next_button = self.footer(
            tr("Continue"), hint=self.hint, secondary=self.skip, cancel_tip=tr("Discard the choices from every round.")
        )
        self.next_button.setMinimumWidth(104)
        self.next_button.clicked.connect(self.proceed)
        for button in self.findChildren(QPushButton):
            button.installEventFilter(self)
        self.fit()

    @property
    def last(self):
        return self.picker.completed + 1 == self.picker.rounds

    def focus_print(self, index):
        for i, button in enumerate(self.buttons):
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus if i == index else Qt.FocusPolicy.ClickFocus)
        self.buttons[index].setFocus()

    def eventFilter(self, button, event):
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut) and button in self.buttons:
            color = PAPER if event.type() == QEvent.Type.FocusIn else "transparent"
            button.parentWidget().setStyleSheet(f"QFrame#pickMat {{border:2px solid {color};border-radius:11px}}")
        if event.type() == QEvent.Type.KeyPress:
            action = safelight_shortcut(event)
            if button in self.buttons and action in ("prev", "next"):
                step = 1 if action == "next" else -1
                self.focus_print((self.buttons.index(button) + step) % 3)
                return True
            if action == "accept" or event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if not event.isAutoRepeat():
                    button.click()
                return True
        return super().eventFilter(button, event)

    def select_print(self, index):
        self.selected = index
        for i, button in enumerate(self.buttons):
            button.setChecked(i == index)
        self.focus_print(index)
        self.next_button.setEnabled(True)
        if self.last:
            changed = print_base(self.frame, self.choices[index]) != self.picker.original
            self.hint.setText(tr("Apply saves one version for this frame.") if changed else tr("The print will stay unchanged."))
        elif index == 1:
            self.hint.setText(tr("Keep the current print for this round."))
        else:
            self.hint.setText(tr("Use {name} in the next round.", name=self.buttons[index].accessibleName()))

    def proceed(self):
        if self.retry:
            self.refresh()
        elif self.selected is not None:
            self.advance(self.selected)

    def advance(self, index):
        self.picker.choose(index)
        if self.picker.completed == self.picker.rounds:
            self.accept()
        else:
            self.refresh()

    def primary(self, title, action, tip):
        self.next_button.setText(title)
        self.next_button.setShortcut(key(action))
        action_tip(self.next_button, tip, action)

    def failed(self, error):
        self.retry = True
        self.stack.setCurrentWidget(self.problem)
        self.hint.setText(tr("Your earlier choices are safe.") if self.picker.completed else tr("Your starting print is unchanged."))
        self.primary(tr("Retry"), "retry", tr("Load the previews for this round again."))
        self.next_button.setEnabled(True)
        self.next_button.setFocus()

    def ready(self, images):
        try:
            prints = [photo(raw) for raw in images]
        except ValueError as exc:
            self.failed(str(exc))
            return
        for preview, image in zip(self.previews, prints, strict=True):
            bounds = preview.size() * preview.devicePixelRatioF()
            scaled = image.scaled(bounds, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            scaled.setDevicePixelRatio(preview.devicePixelRatioF())
            preview.setPixmap(scaled)
        matches = [i for i in (0, 2) if prints[i].toImage() == prints[1].toImage()]
        if len(matches) == 2 and not self.last:
            hint = tr("All three previews match. You can skip this round.")
        elif len(matches) == 1:
            hint = tr("Print {name} looks the same as Current.", name=self.buttons[matches[0]].accessibleName())
        else:
            hint = tr("Choose a print to finish.") if self.last else tr("Choose a print or skip this round.")
        self.hint.setText(hint)
        self.stack.setCurrentIndex(0)
        self.skip.setVisible(not self.last)
        self.focus_print(1)

    def refresh(self):
        self.retry = False
        self.selected = None
        for button in self.buttons:
            button.setChecked(False)
        self.prompt.setText(_prompt(self.picker.progress))
        self.counter.setText(tr("Round {round} of {total}", round=self.picker.completed + 1, total=self.picker.rounds))
        self.stack.setCurrentWidget(self.loading)
        self.hint.clear()
        self.skip.hide()
        self.next_button.setEnabled(False)
        action = "pick_apply" if self.last else "pick_continue"
        self.primary(tr("Apply") if self.last else tr("Continue"), action, description(action))
        self.choices = self.picker.choices()
        batch = tuple(preview_key(self.frame, choice, EDGE) for choice in self.choices)
        self.queue.request_batch(batch, partial(self.live.comparisons, self.frame, self.choices, EDGE), self.ready, self.failed)


def pick_better(parent, row: FrameData, saved: dict, live: LivePreview) -> dict | None:
    dialog = _PickDialog(parent, row, saved, live)
    try:
        dialog.refresh()
        if dialog.exec() and dialog.picker.completed == dialog.picker.rounds and dialog.picker.current != saved:
            return dialog.picker.current
        return None
    finally:
        dialog.queue.cancel()
        dialog.deleteLater()
