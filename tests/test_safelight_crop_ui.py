"""The frame boundary uses the visible scan and keeps a draft until Apply."""

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap, QWheelEvent
from PyQt6.QtTest import QSignalSpy, QTest

from negpy.features.geometry.logic import rotation_drag_angle, straighten_delta_degrees
from safelight_app.darkroom.crop import CropView
from safelight_app.orientation import Orientation, OrientationAction


@pytest.fixture
def view(qapp, request):
    size = getattr(request, "param", (1600, 1067))
    scan = QPixmap(*size)
    scan.fill(QColor("red"))
    with QPainter(scan) as p:
        p.fillRect(scan.rect().adjusted(100, 100, -100, -100), QColor("blue"))
    crop = CropView(None, scan, (0.1, 0.12, 0.88, 0.94))
    crop.resize(900, 576)
    crop.show()
    qapp.processEvents()
    yield crop
    crop.close()
    crop.deleteLater()
    qapp.processEvents()


def test_auto_crop_miss_retry_reset_and_no_change(view):
    attempts = QSignalSpy(view.detect)
    changes = QSignalSpy(view.changed)
    assert not view.has_changes() and not view.reset_button.isEnabled()
    view.auto.click()
    assert len(attempts) == 1 and view.detecting and view.spin.isActive()
    assert not view.tools.isEnabled()
    view.nudge(10, -10)
    view.set_detected(None)
    assert view.notice.isVisible() and view.retry_button.isVisible()
    assert view.box == view.saved and view.tools.isEnabled()
    view.retry_button.click()
    assert len(attempts) == 2 and view.detecting
    view.set_detected((0.08, 0.08, 0.9, 0.87))
    assert not view.notice.isVisible() and not view.detecting and not view.spin.isActive()
    assert view.box == (0.08, 0.08, 0.9, 0.87)
    assert view.has_changes() and view.reset_button.isEnabled() and len(changes) == 1
    view.reset_button.click()
    assert view.box == view.saved and not view.has_changes()
    view.auto.click()
    view.set_detected(view.saved)
    assert view.notice.isVisible() and not view.retry_button.isVisible()
    assert not view.has_changes()


def test_cancel_detection_keeps_a_manual_crop_and_ratio(view):
    view.aspect.setCurrentIndex(1)
    view.nudge(-8, 0)
    draft = view.box
    view.auto.click()
    assert view.detecting
    view.cancel_detection()
    assert not view.detecting and not view.spin.isActive() and view.tools.isEnabled()
    assert view.box == draft and view.has_changes()
    assert view.aspect.currentIndex() == 1


def test_preview_uses_the_box_and_failure_keeps_the_draft(view):
    view.set_detected((0.16, 0.16, 0.82, 0.82))
    draft = view.box
    view.set_preview(True)
    assert view.tools.isHidden()
    image = view.grab().toImage()
    assert image.pixelColor(image.width() // 2, image.height() // 2) == QColor("blue")
    top = round((view.stage.top() + 2) * image.devicePixelRatio())
    assert image.pixelColor(image.width() // 2, top) == QColor("blue")
    view.nudge(-5, 0)
    view.set_busy(True)
    assert not view.tools.isEnabled()
    view.show_error("Proof unavailable.")
    retry = QSignalSpy(view.retry)
    assert view.notice.isVisible()
    assert view.rect().contains(view.notice.geometry())
    view.retry_button.click()
    assert len(retry) == 1 and not view.notice.isVisible()
    view.set_preview(False)
    assert view.box == draft and view.has_changes()
    assert view.tools.isVisible() and view.tools.isEnabled()


def test_moving_the_box_preserves_dimensions_and_stays_on_the_scan(view):
    before = view.bounds()
    start = before.center().toPoint()
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    assert view.drag and view.lens is None
    end = QPoint(1, 1)
    QTest.mouseMove(view, end)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    assert view.box[:2] == (0, 0)
    assert view.bounds().width() == pytest.approx(before.width())
    assert view.bounds().height() == pytest.approx(before.height())
    view.nudge(10000, 10000)
    assert view.box[2:] == pytest.approx((1, 1))
    view.nudge(-1, -10)
    assert view.box[2:] == pytest.approx((1 - 1 / view.image.width(), 1 - 10 / view.image.height()))


@pytest.mark.parametrize("edge", ["nw", "n", "ne", "e", "se", "s", "sw", "w"])
def test_loupe_follows_each_edge_and_corner(view, edge):
    old = view.bounds()
    x = old.left() if "w" in edge else old.right() if "e" in edge else old.center().x()
    y = old.top() if "n" in edge else old.bottom() if "s" in edge else old.center().y()
    point = QPoint(round(x), round(y))
    end = point + QPoint(-15 if "e" in edge else 15, -21 if "s" in edge else 21)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=point)
    assert view.lens is not None and view.active == edge
    QTest.mouseMove(view, end)
    assert view.lens.toPoint() == end
    view.repaint()
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    assert view.lens is None and view.has_changes()
    now = view.bounds()
    for handle, original, changed in zip("wnes", old.getCoords(), now.getCoords()):
        assert abs(original - changed) == pytest.approx((15 if handle in "we" else 21) if handle in edge else 0)


@pytest.mark.parametrize("view,ratio", [((1600, 1067), 1.5), ((1067, 1600), 2 / 3)], indirect=["view"])
def test_three_two_respects_portrait_and_landscape_and_stays_locked(view, ratio):
    before = view.bounds()
    view.aspect.setCurrentIndex(1)
    area = view.bounds()
    assert area.center().x() == pytest.approx(before.center().x())
    assert area.center().y() == pytest.approx(before.center().y())
    assert area.width() / area.height() == pytest.approx(ratio)
    for corner in (True, False):
        rect = view.bounds()
        start = rect.topLeft().toPoint() if corner else QPoint(round(rect.right()), round(rect.center().y()))
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
        end = start + QPoint(18, 16)
        QTest.mouseMove(view, end)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
        rect = view.bounds()
        assert rect.width() / rect.height() == pytest.approx(ratio)
        assert all(0 <= value <= 1 for value in view.box)
    view.reset()
    assert view.aspect.currentIndex() == 0 and not view.has_changes()


def test_keyboard_can_adjust_one_edge_and_return_to_the_full_scan(view):
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Tab)
    assert view.active == "nw"
    QTest.keyClick(view, Qt.Key.Key_Tab)
    assert view.active == "n"
    view.nudge(0, 1)
    x0, y0, x1, y1 = view.saved
    assert view.box == pytest.approx((x0, y0 + 1 / view.image.height(), x1, y1))
    view.nudge(0, -10000)
    assert view.box == pytest.approx((x0, 0, x1, y1))
    view.nudge(0, 10000)
    assert 0 < view.box[1] < y1


def test_help_and_grid_leave_the_crop_alone_and_tools_fit_the_window(view, qapp):
    for w, h in ((1150, 726), (900, 576), (560, 640)):
        view.resize(w, h)
        qapp.processEvents()
        assert view.rect().contains(view.tools.geometry())
        assert view.tools.y() > view.scan.bottom()
        view.info.click()
        assert view.help_card.isVisible()
        assert view.rect().contains(view.help_card.geometry())
        assert view.close_help() and not view.close_help()
    region = view.bounds().toRect().adjusted(5, 5, -5, -5)
    before = view.grab(region).toImage()
    view.grid.click()
    assert before != view.grab(region).toImage()
    assert not view.has_changes()
    view.set_busy(True)
    view.nudge(-10, 0)
    assert not view.has_changes()
    assert not view.tools.isEnabled()


def test_turn_and_flip_keep_the_draft_and_reverse_clockwise_tilt(view):
    view.nudge(12, 10)
    draft = view.box
    left, top, right, bottom = draft
    view.rotate.click()
    assert view.rotating and view.tools.isHidden() and view.rotation.panel.isVisible()
    view.rotate_step(3.56)
    view.turn(OrientationAction.ROTATE_RIGHT)
    assert view.orientation == Orientation(1)
    assert view.box == pytest.approx((1 - bottom, left, 1 - top, right))
    assert view.angle_degrees == 3.56
    view.turn(OrientationAction.FLIP_HORIZONTAL)
    assert view.orientation == Orientation(3, True)
    assert view.box == pytest.approx((top, left, bottom, right))
    assert view.angle_degrees == -3.56
    view.rotation.zero.click()
    assert view.orientation == Orientation()
    assert view.angle_degrees == 0 and view.box == pytest.approx(draft)
    assert view.has_changes()
    view.turn(OrientationAction.ROTATE_LEFT)
    view.turn(OrientationAction.FLIP_VERTICAL)
    assert view.box == pytest.approx((top, left, bottom, right))
    view.rotation.back.click()
    assert not view.rotating and view.tools.isVisible()
    view.reset_button.click()
    assert view.orientation == Orientation() and view.box == view.saved
    assert not view.has_changes()


def test_rotation_changes_enable_apply_and_reverse_without_moving_the_crop(view):
    events = QSignalSpy(view.changed)
    view.rotate.click()
    view.rotate_step(-0.01)
    assert view.has_changes() and view.reset_button.isEnabled()
    view.rotate_step(0.01)
    assert not view.has_changes() and view.box == view.saved
    for _ in range(4):
        view.turn(OrientationAction.ROTATE_RIGHT)
    assert not view.has_changes()
    assert len(events) == 6


@pytest.mark.parametrize("dx,dy", [(230, 35), (15, 190), (-230, -35)])
def test_level_uses_negpy_for_a_displayed_horizon_or_vertical(view, dx, dy):
    view.rotate.click()
    view.rotate_step(1.34)
    view.rotation.level.click()
    assert view.leveling and view.rotation.hint.isVisible()
    start = view.scan.center().toPoint()
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=start)
    assert view.leveling and view.angle_degrees == 1.34
    end = start + QPoint(dx, dy)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(view, end)
    assert view.angle_degrees == 1.34
    view.repaint()
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    assert not view.leveling and view.rotating and not view.rotation.hint.isVisible()
    assert view.angle_degrees == round(1.34 - straighten_delta_degrees(dx, dy), 2)
    assert view.box == view.saved


def test_rotation_drag_survives_a_negpy_preview_and_keeps_its_start(view):
    view.rotate.click()
    center = view.scan.center()
    start = center.toPoint() + QPoint(165, 0)
    end = start + QPoint(-15, 68)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(view, start + QPoint(-1, 14))
    preview = QPixmap(800, 533)
    preview.fill(QColor("green"))
    view.set_image(preview)
    assert view.rotation.drag is not None and view.image.cacheKey() == preview.cacheKey()
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    expected = -rotation_drag_angle(0, (center.x(), center.y()), (start.x(), start.y()), (end.x(), end.y()))
    assert view.angle_degrees == round(expected, 2)
    assert view.rotation.drag is None and view.box == view.saved


def test_precision_scale_wheel_and_direct_entry(view, qapp):
    view.rotate.click()
    scale = view.rotation.scale
    start = scale.rect().center()
    end = start - QPoint(60, 0)
    QTest.mousePress(scale, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseRelease(scale, Qt.MouseButton.LeftButton, pos=end)
    assert view.angle_degrees == 1.0
    QTest.mousePress(scale, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseRelease(scale, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, pos=end)
    assert view.angle_degrees == 1.1
    for modifier, expected in [(Qt.KeyboardModifier.NoModifier, 1.2), (Qt.KeyboardModifier.ShiftModifier, 1.21)]:
        wheel = QWheelEvent(
            start.toPointF(),
            start.toPointF(),
            QPoint(),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            modifier,
            Qt.ScrollPhase.ScrollUpdate,
            False,
        )
        qapp.sendEvent(scale, wheel)
        assert view.angle_degrees == expected
    QTest.mouseDClick(scale, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseRelease(scale, Qt.MouseButton.LeftButton, pos=start)
    assert view.angle_degrees == 0.0
    entry = view.rotation.entry
    for typed, expected in [("2.37", 2.37), ("-1,12", -1.12), ("100", 45.0), ("-50", -45.0), ("nan", -45.0)]:
        entry.setFocus()
        assert view.editing_angle
        QTest.keyClicks(entry, typed)
        QTest.keyClick(entry, Qt.Key.Key_Return)
        assert view.angle_degrees == expected
        assert entry.text() == f"{expected:.2f}" and not view.editing_angle
    entry.setFocus()
    QTest.keyClicks(entry, "15")
    QTest.keyClick(entry, Qt.Key.Key_Escape)
    assert view.angle_degrees == -45
    entry.setFocus()
    QTest.keyClicks(entry, "10.03")
    view.finish_angle()
    assert view.angle_degrees == 10.03


def test_rotate_toolbar_and_level_hint_fit_the_stage_during_preview(view, qapp):
    view.rotate.click()
    view.rotation.level.click()
    for width, height in [(1440, 840), (900, 576), (560, 600)]:
        view.resize(width, height)
        qapp.processEvents()
        assert view.rect().contains(view.rotation.panel.geometry())
        assert view.rect().contains(view.rotation.hint.geometry())
        assert view.scan.bottom() < view.rotation.panel.y()
        for button in (view.rotation.back, view.rotation.level):
            assert button.width() >= button.sizeHint().width()
    view.set_preview(True)
    assert view.rotation.panel.isHidden() and view.rotation.hint.isHidden() and view.tools.isHidden()
    view.set_preview(False)
    assert view.leveling and view.rotation.hint.isVisible()
    view.leave_rotation()
    assert not view.leveling and view.rotating
    view.leave_rotation()
    assert not view.rotating and view.tools.isVisible()


def test_typed_angle_enables_apply_before_focus_leaves_and_escape_discards_it(view):
    view.rotate.click()
    pending = []
    view.changed.connect(lambda: pending.append(view.has_pending_angle()))
    entry = view.rotation.entry
    entry.setFocus()
    QTest.keyClicks(entry, "-")
    assert pending == [False]
    QTest.keyClicks(entry, "4.28")
    assert pending[-1] and view.has_pending_angle() and not view.has_changes()
    QTest.keyClick(entry, Qt.Key.Key_Escape)
    assert not pending[-1] and not view.has_changes()
    entry.setFocus()
    QTest.keyClicks(entry, "1.75")
    assert pending[-1] and view.has_pending_angle()
    view.finish_angle()
    assert not pending[-1] and view.has_changes()
    assert view.angle_degrees == 1.75


def test_locked_crop_follows_the_trimmed_image_without_shrinking_on_repeated_drags(view):
    view.aspect.setCurrentIndex(1)
    initial = view.box
    image = view.image
    view.rotate.click()
    for width in (1500, 1180, 1460, 1280):
        preview = QPixmap(width, 900)
        preview.fill(QColor("green"))
        view.set_image(preview)
        assert view.bounds().width() / view.bounds().height() == pytest.approx(1.5)
    view.set_image(image)
    assert view.box == pytest.approx(initial)
