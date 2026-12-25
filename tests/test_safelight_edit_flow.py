"""Darkroom navigation, proof display and NegPy comparison views."""

from unittest.mock import patch

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtGui import QKeyEvent, QWheelEvent
from PyQt6.QtWidgets import QLabel, QPushButton, QSlider, QToolButton

from negpy.desktop.view.shortcut_registry import display_key
from negpy.features.process.models import ProcessMode
from negpy.features.exposure.papers import profiles_for_mode
from safelight_app.comparisons import grid
from safelight_app.controls import ReviewMenu, key
from safelight_engine import print_base
from safelight_app.roll import latest_settings

pytest_plugins = ("tests.safelight_fixtures",)


def test_sheet_edits_one_reject_or_cycles_only_the_keepers(editor, save_roll):
    editor.sheet()
    editor.sheet_area.tiles[1].findChild(QPushButton, "edit").click()
    assert (editor.mode, editor.edit_index) == ("Darkroom", 1)
    editor.step(1)
    assert editor.edit_index == 1

    editor.sheet()
    editor.page.findChild(QPushButton, "keepers").click()
    assert editor.edit_index == 0
    for delta, index in [(-1, 7), (1, 0), (1, 3), (1, 7), (1, 0)]:
        editor.step(delta)
        assert editor.edit_index == index
    editor.sheet()
    assert editor.session.state.index == 0
    save_roll.assert_not_called()


def test_darkroom_proof_uses_the_sheet_tip_and_follows_the_current_view(editor, qapp):
    editor.edit(0)
    editor.show()
    qapp.processEvents()
    screen = editor.editor
    tips = editor.review_tips
    for title in ("Show Proof", "Show Print"):
        button = screen.baseline
        assert tips.eventFilter(button, QEvent(QEvent.Type.ToolTip))
        tips.eventFilter(button, QEvent(QEvent.Type.Enter))
        assert tips.timer.isActive()
        tips.timer.stop()
        tips.show_tip()
        assert tips.bubble.isVisible()
        assert {label.text() for label in tips.bubble.findChildren(QLabel)} == {title, "Space"}
        assert tips.bubble.findChild(QLabel, "keycap").text() == "Space"
        button.click()
        assert tips.bubble is None
    tips.eventFilter(screen.export, QEvent(QEvent.Type.Enter))
    tips.timer.stop()
    tips.show_tip()
    assert tips.bubble.findChild(QLabel).text() == screen.export.plain_tooltip
    tips.eventFilter(screen.export, QEvent(QEvent.Type.Leave))
    assert tips.bubble is None
    screen.desk.open_group("print")
    screen.help()
    assert screen.desk.scale.dial.toolTip() in tips.bubble.findChild(QLabel).text()


def test_darkroom_menu_aligns_with_more_and_skips_the_caption_and_separators(editor, qapp):
    editor.edit(0)
    editor.show()
    qapp.processEvents()
    screen = editor.editor
    screen.more.click()
    qapp.processEvents()
    menu = qapp.activePopupWidget()
    assert isinstance(menu, ReviewMenu)
    try:
        assert not menu.caption.isEnabled()
        assert screen.number in menu.caption.text()
        assert menu.geometry().right() <= screen.more.mapToGlobal(screen.more.rect().topRight()).x() + 1
        bindings = {entry.text(): entry.data() for entry in menu.actions()}
        assert bindings["Collapse Tools"] == display_key(key("escape"))
        assert bindings["Keyboard Shortcuts"] == display_key(key("keys"))
        assert bindings["Feedback"] == display_key(key("feedback"))
        QTest.keyClick(menu, Qt.Key.Key_Home)
        assert menu.activeAction().text() == "Print Settings…"
        QTest.keyClick(menu, Qt.Key.Key_Down)
        assert menu.activeAction().text() == "Collapse Tools"
        QTest.keyClick(menu, Qt.Key.Key_Return)
        assert screen.desk.position.folded
    finally:
        menu.close()


def test_darkroom_menu_tracks_the_active_proof_and_escape_action(editor, qapp):
    editor.edit(1)
    editor.show()
    qapp.processEvents()
    screen = editor.editor
    screen.desk.open_group("print")
    screen.show_proof(True)
    screen.more.click()
    menu = qapp.activePopupWidget()
    assert isinstance(menu, ReviewMenu)
    try:
        bindings = {entry.text(): entry.data() for entry in menu.actions()}
        assert bindings["Show Print"] == display_key(key("loupe"))
        assert "Restore Proof…" not in bindings
        assert not bindings["Collapse Tools"]
        assert bindings["Back to Tools"] == display_key(key("escape"))
        QTest.keyClick(menu, Qt.Key.Key_End)
        QTest.keyClick(menu, Qt.Key.Key_Up)
        QTest.keyClick(menu, Qt.Key.Key_Up)
        assert menu.activeAction().text() == "Back to Tools"
        QTest.keyClick(menu, Qt.Key.Key_Escape)
        assert screen.desk.group == "print" and screen.showing
    finally:
        menu.close()


def test_space_shows_the_rotated_proof_then_restores_the_edit(editor, save_roll, store):
    editor.edit(1)
    edited = editor.picture.original.toImage()
    assert not edited.isNull()
    space = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
    assert editor.handle_key(space)
    proof = editor.picture.original
    assert (proof.width(), proof.height()) == (64, 96)
    assert proof.toImage() != edited
    assert editor.handle_key(space)
    assert editor.picture.original.toImage() == edited
    assert editor.session.roll == store.load(editor.session.roll["key"])
    save_roll.assert_not_called()


@pytest.mark.parametrize("edit_roll", [ProcessMode.C41, ProcessMode.BW], indirect=True)
def test_papers_and_color_controls_follow_the_film(editor):
    editor.edit(0)
    bw = editor.session.roll["bw"]
    editor.editor.desk.profile.click()
    panel = editor.editor.profiles
    mode = ProcessMode.BW if bw else ProcessMode.C41
    choices = {choice for group in panel.groups.values() for choice in group}
    assert {choice.paper for choice in choices if choice.mode == mode} == {key for key, _ in profiles_for_mode(mode)}
    assert all(choice.mono for choice in choices) == bw
    editor.editor.cancel.click()
    settings = dict(latest_settings(editor.session.frames[0]), values=[10, 20, 30, 40, 50])
    editor.change("Print", settings)
    editor.edit(0)
    values = sorted(slider.value() for slider in editor.page.findChildren(QSlider))
    assert values == ([0] * 6 + [10, 20, 25] if bw else [0] * 7 + [10, 20, 25, 30, 40, 50])
    assert bool(editor.page.findChild(QToolButton, "wheel")) == (not bw)
    editor.editor.start("tone")
    assert editor.editor.table.color_button.isHidden() == bw


def drag(widget, start, end):
    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(widget, end)
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=end)
    widget.repaint()


def open_tool(window, qapp, kind="strip"):
    window.show()
    window.edit(0, [0, 3, 7])
    qapp.processEvents()
    window.picture.findChild(QToolButton, kind).click()
    qapp.processEvents()
    return window.editor, window.editor.table


@pytest.mark.parametrize("key", [Qt.Key.Key_Space, Qt.Key.Key_Return])
def test_focused_strip_button_opens_the_tool_instead_of_the_proof(editor, qapp, key):
    editor.edit(0)
    editor.show()
    editor.activateWindow()
    qapp.processEvents()
    strip = editor.picture.findChild(QToolButton, "strip")
    strip.setFocus(Qt.FocusReason.TabFocusReason)
    assert strip.hasFocus()
    QTest.keyClick(strip, key)
    assert editor.editor.table is not None
    assert not editor.editor.showing


@pytest.mark.parametrize("kind", ["wheel", "strip"])
@pytest.mark.parametrize("key", [None, Qt.Key.Key_Space, Qt.Key.Key_Return])
def test_cancel_keeps_print_history_and_queue(editor, qapp, save_roll, store, kind, key):
    screen, table = open_tool(editor, qapp, kind)
    before = store.load(editor.session.roll["key"])
    assert not screen.compare.isEnabled() and not screen.apply.isEnabled()
    screen.choose(1)
    table.loupe.click()
    editor.step(1)
    assert editor.edit_index == 0
    screen.compare.click()
    assert table.review and table.detail
    if key is None:
        screen.cancel.click()
    else:
        editor.activateWindow()
        qapp.processEvents()
        screen.cancel.setFocus(Qt.FocusReason.TabFocusReason)
        assert screen.cancel.hasFocus()
        QTest.keyClick(screen.cancel, key)
    assert screen.table is None
    assert editor.session.roll == store.load(before["key"]) == before
    save_roll.assert_not_called()
    editor.step(1)
    assert editor.edit_index == 3


def test_strip_loupe_filter_and_split_keep_the_same_sample_and_save_once(editor, qapp, save_roll, store):
    screen, table = open_tool(editor, qapp)
    row = editor.session.frames[0]
    before = latest_settings(row)
    assert len(table.cells) == 5
    center = table.band().center().toPoint()
    drag(table, center, center + QPoint(0, -50))
    assert table.band().center().y() == pytest.approx(center.y() - 50, abs=1)
    assert not screen.dirty
    table.grade.chosen.emit(2)
    table.repaint()
    QTest.mouseClick(table, Qt.MouseButton.LeftButton, pos=table.cells[13].center().toPoint())
    assert table.index == 13
    assert len(table.images) == 25
    table.loupe.click()
    table.repaint()
    assert len(table.cells) == 25
    start = table.target().center().toPoint()
    drag(table, start, start + QPoint(-20, 30))
    corner = table.target().bottomRight().toPoint()
    width = table.span
    drag(table, corner, corner - QPoint(30, 30))
    assert table.span < width
    region = table.source()
    table.color_button.click()
    assert table.view == "loupe" and table.source() == region
    table.direct.click()
    assert set(table.filters.cells) == set(range(25))
    point = (table.filters.cells[19][2] + QPointF(120, 120)).toPoint()
    QTest.mouseClick(table.filters, Qt.MouseButton.LeftButton, pos=point)
    assert table.index == 19
    expected = grid(row, grid(row, before, "tone")[13], "color")[19]
    assert print_base(row, screen.draft.settings) == print_base(row, expected)
    table.frames.click()
    assert table.view == "frames" and table.index == 19
    QTest.keyClick(editor, Qt.Key.Key_2)
    QTest.keyClick(editor, Qt.Key.Key_C)
    assert table.review and table.detail and table.source() == region
    divider = table.print_rect.center().toPoint()
    drag(table, divider, divider + QPoint(40, 0))
    assert table.divider > 0.5
    table.whole.click()
    assert not table.detail
    QTest.keyClick(editor, Qt.Key.Key_F)
    assert not table.split
    QTest.keyPress(editor, Qt.Key.Key_Space)
    assert table.holding
    QTest.keyRelease(editor, Qt.Key.Key_Space)
    assert not table.holding
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    assert not table.review and table.view == "loupe" and table.source() == region
    save_roll.assert_not_called()
    screen.apply.click()
    assert screen.table is None
    save_roll.assert_called_once()
    saved = store.load(editor.session.roll["key"])["frames"][0]
    assert len(saved["history"]) == 2
    assert print_base(saved, latest_settings(saved)) == print_base(row, expected)
    editor.step(1)
    assert editor.edit_index == 3


def test_compare_untouched_or_back_to_current_is_a_noop(editor, qapp, save_roll):
    screen, table = open_tool(editor, qapp, "wheel")
    assert table.index == 12
    screen.choose(21)
    screen.choose(12)
    assert not screen.dirty and not screen.apply.isEnabled()
    screen.commit()
    save_roll.assert_not_called()


def test_apply_failure_can_be_retried(editor, qapp, save_roll, safelight):
    screen, table = open_tool(editor, qapp, "wheel")
    screen.choose(19)
    save_roll.side_effect = OSError("No space")
    with patch.object(safelight.QMessageBox, "warning") as warning:
        screen.apply.click()
    warning.assert_called_once()
    assert screen.table is table and screen.dirty
    save_roll.reset_mock(side_effect=True)
    screen.apply.click()
    save_roll.assert_called_once()
    assert screen.table is None


@pytest.mark.parametrize("cancel", [True, False])
def test_pick_better_commits_only_the_finished_print(editor, save_roll, cancel):
    editor.edit(3)
    row = editor.session.frames[3]
    saved = latest_settings(row)
    choice = grid(row, saved, "color")[19]
    with patch("safelight_app.pick_dialog.pick_better", return_value=None if cancel else choice) as pick:
        editor.editor.start("pick")
    pick.assert_called_once_with(editor, row, saved, editor.editor.live)
    assert save_roll.call_count == int(not cancel)
    assert print_base(row, latest_settings(editor.session.frames[3])) == print_base(row, saved if cancel else choice)


def test_light_table_fits_pans_zooms_and_docks_without_saving(editor, qapp, save_roll):
    editor.show()
    editor.resize(900, 650)
    editor.edit(0)
    qapp.processEvents()
    desk = editor.picture
    assert desk.fit_button.isHidden() and desk.offset.isNull()
    assert desk.space().contains(desk.area)
    center = desk.area.center().toPoint()
    drag(desk, center, center + QPoint(55, 24))
    assert desk.offset == QPointF(55, 24)
    fixed = desk.area.center() + QPointF(48, 28)
    desk.zoom(fixed, 2)
    assert fixed - desk.area.center() == QPointF(96, 56)
    desk.fit_button.click()
    assert desk.offset.isNull() and desk.level == 1
    cursor = QPointF(center + QPoint(60, -40))
    for dy in (120, -120):
        wheel = QWheelEvent(
            cursor,
            desk.mapToGlobal(cursor),
            QPoint(),
            QPoint(0, dy),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ControlModifier,
            Qt.ScrollPhase.ScrollUpdate,
            False,
        )
        assert qapp.sendEvent(desk, wheel)
        assert (cursor - desk.area.center()).x() / desk.level == pytest.approx((cursor - desk.space().center()).x())
        if dy > 0:
            assert desk.level > 1
    assert desk.level == pytest.approx(1)
    desk.center()
    for side in ("top", "right", "bottom", "left"):
        desk.dock(side)
        assert desk.rect().contains(desk.box.geometry())
        assert not desk.area.intersects(QRectF(desk.box.geometry()))
        desk.open_group("color")
        assert desk.scale.vertical == (side in ("left", "right"))
        assert desk.rect().contains(desk.box.geometry())
        desk.close_group()
    desk.fold.click()
    assert desk.mini.isVisible()
    desk.mini.click()
    assert desk.grip.isVisible()
    save_roll.assert_not_called()


def test_failed_tool_switch_preserves_first_choice(editor, qapp, safelight, save_roll):
    screen, table = open_tool(editor, qapp)
    screen.choose(13)
    selected = screen.draft.settings
    with (
        patch.object(screen.grid_queue, "request_batch", side_effect=lambda key, work, ready, failed: failed("Missing scan")),
        patch.object(safelight.QMessageBox, "warning") as warning,
    ):
        table.color_button.click()
    warning.assert_called_once()
    assert screen.table is table and table.tone and table.index == 13 and table.images
    assert screen.draft.settings == selected and screen.apply.isEnabled()
    save_roll.assert_not_called()


def test_restore_proof_preserves_current_orientation(editor, save_roll):
    editor.edit(1)
    screen = editor.editor
    origin = latest_settings(screen.row)
    editor.picture.dials["sharpen"].setValue(44)
    save_roll.reset_mock()
    with patch("safelight_app.darkroom.editor.SafelightAlert.run", return_value=1):
        screen.restore()
    save_roll.assert_called_once()
    assert latest_settings(editor.session.frames[1]) == origin
    assert len(editor.session.frames[1]["history"]) == 4


def test_sides_and_scale_respond_to_pointer_and_keyboard(editor, qapp, save_roll):
    editor.show()
    editor.edit(0)
    qapp.processEvents()
    desk = editor.picture
    grip = desk.grip
    destination = grip.mapFrom(desk, QPoint(26, 140))
    drag(grip, grip.rect().center(), destination)
    assert desk.position.edge == "left" and desk.position.floating is None
    desk.open_group("print")
    qapp.processEvents()
    scale = desk.scale
    start = scale.rect().center()
    drag(scale, start, start + QPoint(0, 42))
    assert latest_settings(editor.session.frames[0])["values"][0] == 7
    save_roll.assert_called_once()
    QTest.keyClick(scale, Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier)
    assert latest_settings(editor.session.frames[0])["values"][0] == 17


def test_toolbar_rotate_and_mirror_use_the_frame_orientation(editor, qapp):
    editor.show()
    editor.edit(0)
    qapp.processEvents()
    editor.picture.rotate.click()
    popup = qapp.activePopupWidget()
    assert popup
    action = popup.actions()[1]
    popup.close()
    action.trigger()
    assert latest_settings(editor.session.frames[0])["q"] == 1


def test_apply_preserves_exact_negpy_choices_after_reopen_and_finish(editor, store, save_roll, qapp):
    # Density 0.4 on this proof cannot round-trip through the relative dial position.
    editor.session.frames[0]["config"].update(density=0.875, grade=125)
    screen, table = open_tool(editor, qapp)
    row = editor.session.frames[0]
    expected = grid(row, grid(row, latest_settings(row), "tone")[0], "color")[19]
    screen.choose(0)
    table.color_button.click()
    screen.choose(19)
    screen.compare.click()
    assert table.review
    save_roll.assert_not_called()
    with patch("safelight_app.darkroom.editor.SafelightAlert.warning") as warning:
        screen.apply.click()
    warning.assert_not_called()
    save_roll.assert_called_once()
    key = editor.session.roll["key"]
    editor.open_roll(store.load(key))
    editor.edit(0)
    reopened = editor.session.frames[0]
    assert len(reopened["history"]) == 2
    assert print_base(reopened, latest_settings(reopened)) == print_base(row, expected)
    editor.editor.start("tone")
    assert editor.editor.table.index == 0 and not editor.editor.dirty
    editor.editor.table.color_button.click()
    assert editor.editor.table.index == 19 and not editor.editor.dirty
    editor.editor.cancel.click()
    editor.picture.open_group("finish")
    editor.picture.dials["sharpen"].setValue(44)
    finished = store.load(key)["frames"][0]
    assert len(finished["history"]) == 3
    result = print_base(finished, latest_settings(finished))
    assert result.exposure == print_base(row, expected).exposure
    assert result.lab.sharpen == 0.44


def test_tool_header_centers_the_back_arrow_on_the_grip(editor, qapp):
    editor.edit(0)
    editor.show()
    qapp.processEvents()
    desk = editor.picture
    back = desk.back
    for group in ("print", "color", "finish"):
        desk.open_group(group)
        image = back.grab().toImage()
        ratio = image.devicePixelRatio()
        rows = [y for y in range(image.height()) if any(image.pixelColor(x, y).red() > 150 for x in range(round(20 * ratio)))]
        center = back.y() + (min(rows) + max(rows) + 1) / (2 * ratio)
        assert center == pytest.approx(desk.grip.y() + desk.grip.height() / 2, abs=0.5)
        arrow = QPoint(13, back.height() // 2)
        assert desk.box.childAt(back.pos() + arrow) is back
        QTest.mouseClick(back, Qt.MouseButton.LeftButton, pos=arrow)
        assert desk.group is None


@pytest.mark.parametrize("edge", ["bottom", "left"])
def test_adjustment_scale_shows_a_gold_outline_only_with_focus(editor, qapp, edge):
    from safelight_app.darkroom.widgets import GOLD

    editor.edit(0)
    editor.show()
    editor.activateWindow()
    qapp.processEvents()
    desk = editor.picture
    desk.open_group("color")
    desk.dock(edge)
    scale = desk.scale
    scale.setFocus(Qt.FocusReason.TabFocusReason)
    assert scale.hasFocus()
    focused = scale.grab().toImage()
    assert focused.pixelColor(1, focused.height() // 2).name() == GOLD
    QTest.keyClick(scale, Qt.Key.Key_Tab)
    assert not scale.hasFocus()
    unfocused = scale.grab().toImage()
    assert unfocused.pixelColor(1, unfocused.height() // 2).name() != GOLD


def test_scale_views_share_filters_and_keep_the_active_adjustment(editor, qapp, save_roll, store):
    editor.show()
    editor.edit(0)
    qapp.processEvents()
    desk = editor.picture
    key = Qt.Key
    QTest.keyClick(editor, key.Key_C)
    assert desk.group == "color"
    QTest.keyClick(desk.scale, key.Key_2)
    assert desk.active == "tint"
    dial = desk.scale.dial
    QTest.mouseClick(dial, Qt.MouseButton.LeftButton, pos=dial.number_rect().center().toPoint())
    assert desk.entry.isVisible()
    QTest.keyClicks(desk.entry, "-123")
    QTest.keyClick(desk.entry, key.Key_Escape)
    assert desk.entry.isHidden()
    save_roll.assert_not_called()
    QTest.keyClick(dial, key.Key_Return)
    QTest.keyClicks(desk.entry, "-123")
    QTest.keyClick(desk.entry, key.Key_Return)
    assert dial.value() == -123
    color = desk.scopes["color"]
    color.setCurrentIndex(1)
    assert desk.scale.dial is dial and dial.caption == desk.aliases["tint"]
    assert not color.is_edited(0)
    save_roll.assert_called_once()
    QTest.keyClick(desk.scale, key.Key_1)
    QTest.keyClick(desk.scale, key.Key_End)
    assert desk.dials["cyan"].value() == 334
    color.setCurrentIndex(0)
    assert color.is_edited(1)
    assert desk.active == "warmth" and dial.value() == -123
    QTest.keyClick(desk.scale, key.Key_F)
    assert desk.group == "finish"
    QTest.keyClick(desk.scale, key.Key_C)
    assert desk.active == "warmth" and desk.group == "color"
    assert save_roll.call_count == 2
    frame = store.load(editor.session.roll["key"])["frames"][0]
    exposure = print_base(frame, latest_settings(frame)).exposure
    assert exposure.wb_magenta == pytest.approx(-0.369)
    assert exposure.wb_cyan == 1


def test_print_scope_indicator_and_exact_entry_follow_the_selected_scale(editor, qapp, save_roll):
    editor.show()
    editor.edit(0)
    qapp.processEvents()
    desk = editor.picture
    key = Qt.Key
    QTest.keyClick(editor, key.Key_P)
    QTest.keyClick(desk.scale, key.Key_2)
    scope = desk.scopes["print"]
    scope.setCurrentIndex(1)
    assert desk.active == "shadow_contrast"
    QTest.keyClick(desk.scale, key.Key_Return)
    QTest.keyClicks(desk.entry, "120")
    QTest.keyClick(desk.entry, key.Key_Return)
    assert desk.scale.dial.value() == 50
    scope.setCurrentIndex(2)
    assert scope.is_edited(1) and not scope.is_edited(0)
    assert desk.active == "highlight_contrast" and desk.scale.dial.value() == 0
    QTest.keyClick(desk.scale, key.Key_Home)
    frame = editor.session.frames[0]
    exp = print_base(frame, latest_settings(frame)).exposure
    assert (exp.shadow_grade, exp.highlight_grade) == (-50, 50)
    scope.setCurrentIndex(1)
    desk.zero.click()
    scope.setCurrentIndex(0)
    assert not scope.is_edited(1) and scope.is_edited(2)
    assert desk.active == "contrast"
    assert save_roll.call_count == 3


def test_scale_drag_speed_changes_during_one_gesture(editor, qapp, save_roll):
    from PyQt6.QtGui import QMouseEvent

    editor.show()
    editor.edit(0)
    qapp.processEvents()
    desk = editor.picture
    desk.open_group("print")
    scale = desk.scale
    start = scale.rect().center()
    QTest.mousePress(scale, Qt.MouseButton.LeftButton, pos=start)
    for dx, modifier, value in ((-30, Qt.KeyboardModifier.AltModifier, 25), (-60, Qt.KeyboardModifier.ShiftModifier, 26)):
        position = QPointF(start + QPoint(dx, 0))
        event = QMouseEvent(QEvent.Type.MouseMove, position, position, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, modifier)
        qapp.sendEvent(scale, event)
        assert scale.dial.value() == value
    save_roll.assert_not_called()
    QTest.mouseRelease(scale, Qt.MouseButton.LeftButton, pos=start - QPoint(60, 0))
    save_roll.assert_called_once()
    QTest.mouseClick(scale, Qt.MouseButton.LeftButton, pos=start + QPoint(42, 0))
    QTest.mouseDClick(scale, Qt.MouseButton.LeftButton, pos=start + QPoint(42, 0))
    assert scale.dial.value() == 0 and not scale.click.isActive()
    assert save_roll.call_count == 2


def test_escape_cancels_scale_drag_and_a_tick_previews_before_save(editor, qapp, save_roll):
    editor.show()
    editor.edit(0)
    qapp.processEvents()
    desk = editor.picture
    desk.open_group("print")
    scale = desk.scale
    start = scale.rect().center()
    QTest.mousePress(scale, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(scale, start - QPoint(60, 0))
    assert scale.dial.value() == 10
    QTest.keyClick(scale, Qt.Key.Key_Escape)
    QTest.mouseRelease(scale, Qt.MouseButton.LeftButton, pos=start - QPoint(60, 0))
    assert scale.dial.value() == 0 and desk.group == "print"
    QTest.mouseClick(scale, Qt.MouseButton.LeftButton, pos=start + QPoint(60, 0))
    assert scale.dial.value() == 10
    save_roll.assert_not_called()
    QTest.mouseClick(desk.back, Qt.MouseButton.LeftButton)
    assert desk.group is None
    assert latest_settings(editor.session.frames[0])["values"][0] == 10
    save_roll.assert_called_once()


def test_explicit_reset_clears_a_filter_between_the_scale_marks(editor, save_roll):
    editor.session.frames[0]["config"].update(wb_cyan=0.001)
    editor.edit(0)
    desk = editor.picture
    desk.open_group("color")
    desk.scopes["color"].setCurrentIndex(1)
    desk.activate("cyan")
    assert desk.scale.dial.value() == 0
    save_roll.assert_not_called()
    desk.zero.click()
    save_roll.assert_called_once()
    row = editor.session.frames[0]
    assert print_base(row, latest_settings(row)).exposure.wb_cyan == 0
    assert row["config"]["wb_cyan"] == 0.001
