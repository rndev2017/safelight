"""Pick Better keeps each round local until the photographer finishes."""

from functools import partial

from PyQt6.QtCore import QSize
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QGridLayout

from negpy.desktop.view.styles import templates
from negpy.features.pickbetter.models import PICK_PARAMS
from negpy.kernel.system.i18n import tr
from safelight_view import SafelightDialog

from .comparisons import PickBetter
from .darkroom.widgets import CENTER, label, photo
from .live_preview import LivePreview
from .previews import PreviewQueue, preview_key
from .roll import FrameData


def pick_better(parent, row: FrameData, saved: dict, live: LivePreview) -> dict | None:
    picker = PickBetter(row, saved)
    dialog = SafelightDialog(parent, tr("Pick Better"))
    queue = PreviewQueue(dialog, pool=live.pool)
    status = label("")
    dialog.body.addWidget(status)
    grid = QGridLayout()
    dialog.body.addLayout(grid)
    screen = dialog.screen()
    assert screen is not None
    available = screen.availableGeometry()
    size = QSize(min(360, (available.width() - 200) // 3), min(420, available.height() - 260))
    buttons = []

    def choose(index):
        picker.choose(index)
        if picker.completed == picker.rounds:
            dialog.accept()
        else:
            refresh()

    for index, title in enumerate((tr("A"), tr("Current"), tr("B"))):
        button = templates.labeled_action("", "", title)
        button.setAccessibleName(title)
        button.setFixedSize(size)
        button.setIconSize(size - QSize(16, 16))
        button.setAutoDefault(False)
        button.clicked.connect(partial(choose, index))
        grid.addWidget(button, 0, index)
        caption = label(title)
        caption.setAlignment(CENTER)
        grid.addWidget(caption, 1, index)
        buttons.append(button)
    cancel = dialog.footer(tr("Cancel"), cancel=False)
    cancel.clicked.connect(dialog.reject)

    def failed(error):
        status.setText(tr("Preview failed: {error}", error=error))

    def ready(images):
        try:
            prints = [photo(raw) for raw in images]
        except ValueError as exc:
            failed(str(exc))
            return
        for button, image in zip(buttons, prints, strict=True):
            button.setIcon(QIcon(image))
            button.setEnabled(True)
        progress = picker.progress
        param = PICK_PARAMS[progress.param_order[progress.param_index]]
        status.setText(tr("Round {round} · {name}", round=f"{picker.completed + 1}/{picker.rounds}", name=tr(param.name)))
        buttons[1].setFocus()

    def refresh():
        status.setText(tr("Printing Pick Better…"))
        for button in buttons:
            button.setEnabled(False)
            button.setIcon(QIcon())
        choices = picker.choices()
        key = tuple(preview_key(row, choice, 580) for choice in choices)
        queue.request_batch(key, partial(live.comparisons, row, choices, 580), ready, failed)

    refresh()
    try:
        if dialog.exec() and picker.completed == picker.rounds and picker.current != saved:
            return picker.current
        return None
    finally:
        queue.cancel()
        dialog.deleteLater()
