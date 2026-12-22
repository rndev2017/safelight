"""Composition of Safelight actions in the displayed frame."""

from dataclasses import replace

import pytest
from PIL import Image
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QPushButton

from negpy.features.geometry.models import GeometryConfig
from safelight_app.orientation import Orientation, OrientationAction

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize(
    ("action", "transform"),
    [
        (OrientationAction.ROTATE_LEFT, Image.Transpose.ROTATE_90),
        (OrientationAction.ROTATE_RIGHT, Image.Transpose.ROTATE_270),
        (OrientationAction.FLIP_HORIZONTAL, Image.Transpose.FLIP_LEFT_RIGHT),
        (OrientationAction.FLIP_VERTICAL, Image.Transpose.FLIP_TOP_BOTTOM),
    ],
)
def test_action_matches_transforming_the_displayed_pixels(turns, mirror, action, transform):
    source = Image.frombytes("L", (3, 2), bytes(range(6)))
    start = Orientation(turns, mirror)
    expected = start.apply_to_proof(source).transpose(transform)
    assert start.changed(action).apply_to_proof(source) == expected


def test_geometry_preserves_the_proof_crop_and_tilt_under_a_flip_then_turn():
    proof = GeometryConfig(rotation=1, crop_rect=(0.125, 0.25, 0.5, 0.875), fine_rotation=2.5)
    oriented = Orientation(quarter_turns=1, mirror=True).apply_to_geometry(proof)
    assert oriented == replace(proof, rotation=2, flip_horizontal=True, crop_rect=(0.125, 0.5, 0.75, 0.875), fine_rotation=-2.5)


@pytest.mark.parametrize(
    ("button", "key", "name", "turns", "mirror"),
    [
        ("left", Qt.Key.Key_BracketLeft, "Rotate left", 3, False),
        ("right", Qt.Key.Key_BracketRight, "Rotate right", 1, False),
        ("flip", Qt.Key.Key_H, "Flip horizontal", 0, True),
        ("vertical", Qt.Key.Key_V, "Flip vertical", 2, True),
    ],
)
def test_review_button_and_darkroom_shortcut_save_the_same_action(editor, store, save_roll, button, key, name, turns, mirror):
    editor.page.findChild(QPushButton, button).click()
    editor.edit(6)
    assert editor.handle_key(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
    assert save_roll.call_count == 2
    roll = store.load(editor.session.roll["key"])
    for frame in roll["frames"][5:7]:
        original, changed = frame["history"]
        assert changed["name"] == name
        assert changed["settings"] == dict(original["settings"], q=turns, m=mirror)
