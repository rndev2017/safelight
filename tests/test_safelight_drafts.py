"""One edit applies to the intended revision of each original frame."""

from copy import deepcopy

import pytest

from safelight_app.edits import EditDraft, StaleEdit, prepare_edits
from safelight_app.roll import latest_settings

pytest_plugins = ("tests.safelight_fixtures",)


def test_proposal_is_detached_and_unchanged_apply_is_free(edit_roll):
    original = deepcopy(edit_roll)
    draft = EditDraft.start(edit_roll, 5)
    assert prepare_edits(edit_roll, "Print", [draft]) is edit_roll
    settings = draft.settings
    settings["values"][0] = 21
    proposed = draft.propose(settings)
    settings["values"][0] = 44
    assert edit_roll == original
    candidate = prepare_edits(edit_roll, "Density", [proposed])
    assert latest_settings(candidate["frames"][5])["values"][0] == 21
    assert edit_roll == original


def test_new_note_survives_group_edit_of_identical_scans(edit_roll):
    frames = edit_roll["frames"]
    assert frames[5]["asset"]["hash"] == frames[6]["asset"]["hash"]
    drafts = [EditDraft.start(edit_roll, i) for i in (5, 6)]
    frames[5]["note"] = "Check focus"
    candidate = prepare_edits(edit_roll, "Turn", [d.propose(dict(d.settings, q=1)) for d in drafts])
    assert candidate["frames"][5]["note"] == "Check focus"
    for i in (5, 6):
        assert len(candidate["frames"][i]["history"]) == 2
        assert latest_settings(candidate["frames"][i]) == dict(latest_settings(frames[i]), q=1)
    assert candidate["frames"][0] is frames[0]


@pytest.mark.parametrize("conflict", ["roll", "scan", "append", "replace", "duplicate"])
def test_one_conflict_rejects_the_whole_edit(edit_roll, conflict):
    drafts = [EditDraft.start(edit_roll, i) for i in (5, 6)]
    changed = [d.propose(dict(d.settings, m=True)) for d in drafts]
    row = edit_roll["frames"][6]
    if conflict == "roll":
        edit_roll["key"] = "b" * 32
    elif conflict == "scan":
        row["asset"]["path"] += ".bak"
    elif conflict == "append":
        row["history"].append(deepcopy(row["history"][0]))
    elif conflict == "replace":
        latest_settings(row)["sharp"] = 48
    else:
        changed.append(changed[1])
    before = deepcopy(edit_roll)
    with pytest.raises(StaleEdit):
        prepare_edits(edit_roll, "Flip", changed)
    assert edit_roll == before


def test_restore_is_explicit_even_for_identical_settings(edit_roll):
    draft = EditDraft.start(edit_roll, 3)
    saved = prepare_edits(edit_roll, "Restored V0", [draft], restore=True)
    first, restored = saved["frames"][3]["history"]
    assert restored["settings"] == first["settings"]
    assert restored["name"] == "Restored V0"
