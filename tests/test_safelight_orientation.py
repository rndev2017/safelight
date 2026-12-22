"""Safelight orientation across proof display, NegPy export and the film strip."""

import io

import pytest
from PIL import Image

from negpy.kernel.image.logic import calculate_file_hash
from negpy.services.export.contact_sheet_layout import MM_PER_INCH
from safelight_print import ContactPrint

pytest_plugins = ("tests.safelight_fixtures",)

LEFT, RIGHT, FLIP_HORIZONTAL, FLIP_VERTICAL = -1, 1, 0, 2


def corners(image):
    # A through D label the four print tones from lightest to darkest.
    levels = image.convert("L").resize((2, 2), Image.Resampling.NEAREST).tobytes()
    assert len(set(levels)) == 4
    labels = dict(zip(sorted(levels, reverse=True), "ABCD", strict=True))
    return "".join(labels[level] for level in levels)


@pytest.fixture
def asymmetric_roll(safelight, store, roll_file):
    roll = store.load(roll_file.parent.name)
    frame = roll["frames"][5]
    asset = frame["asset"]
    scan = Image.frombytes("L", (2, 2), bytes([30, 75, 140, 210])).convert("RGB")
    scan.resize((192, 128), Image.Resampling.NEAREST).save(asset["path"])
    asset["hash"] = calculate_file_hash(asset["path"])
    original = safelight.develop(frame, frame["history"][0]["settings"], edge=0)
    store.write_proof(roll["key"], 5, original)
    store.save(roll)
    return roll


@pytest.mark.parametrize(
    ("actions", "q", "mirror", "upright", "on_film"),
    [
        ((), 0, False, "ABCD", "ABCD"),
        ((RIGHT,), 1, False, "CADB", "ABCD"),
        ((RIGHT, RIGHT), 2, False, "DCBA", "DCBA"),
        ((LEFT,), 3, False, "BDAC", "ABCD"),
        ((FLIP_HORIZONTAL,), 0, True, "BADC", "BADC"),
        ((RIGHT, FLIP_VERTICAL), 1, True, "DBCA", "BADC"),
        ((FLIP_VERTICAL,), 2, True, "CDAB", "CDAB"),
        ((RIGHT, FLIP_HORIZONTAL), 3, True, "ACBD", "BADC"),
    ],
)
def test_saved_orientation_on_proof_export_and_strip(
    safelight, safelight_window, store, asymmetric_roll, actions, q, mirror, upright, on_film
):
    safelight_window.open_roll(asymmetric_roll)
    for action in actions:
        safelight_window.turn(action)

    roll = store.load(asymmetric_roll["key"])
    frame = roll["frames"][5]
    settings = frame["history"][-1]["settings"]
    assert (settings["q"], settings["m"]) == (q, mirror)
    proof = safelight.proof(roll, 5, (192, 192))
    assert corners(proof) == upright
    with Image.open(io.BytesIO(safelight.develop(frame, settings, edge=0))) as export:
        assert export.size == proof.size
        assert corners(export) == upright

    job = ContactPrint(roll, safelight.proof, indices=[2, 5])
    assert job.indices == [5]
    strip = job.plan.pages[0].strips[0]
    dpi = 100
    sheet = job.render(0, dpi=dpi)
    scale = dpi / MM_PER_INCH
    left, top = strip.x * scale, strip.y * scale
    right, bottom = left + strip.length * scale, top + job.plan.geometry.width * scale
    assert corners(sheet.crop((left, top, right, bottom))) == on_film


@pytest.mark.parametrize(("action", "count"), [(RIGHT, 4), (FLIP_HORIZONTAL, 2), (FLIP_VERTICAL, 2)])
def test_full_cycle_restores_the_starting_edit(safelight_window, store, roll_file, action, count):
    key = roll_file.parent.name
    safelight_window.open_roll(store.load(key))
    safelight_window.turn(LEFT)
    initial = store.load(key)["frames"][5]["history"][-1]["settings"]
    for _ in range(count):
        safelight_window.turn(action)
    assert store.load(key)["frames"][5]["history"][-1]["settings"] == initial
