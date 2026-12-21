from safelight_marks import pencil
from safelight_review import DECISIONS


def test_decision_actions_keep_eraser_in_same_slot():
    assert DECISIONS[""] == ("reject", "keep")
    assert DECISIONS["keep"] == ("reject", "")
    assert DECISIONS["reject"] == ("keep", "")
    for current, actions in DECISIONS.items():
        assert current not in actions


def test_pencil_is_stable_per_frame():
    for status in ("keep", "reject"):
        first = pencil((320, 240), status, 1)
        alpha = first.getchannel("A")
        assert alpha.getextrema()[0] == 0 and alpha.getextrema()[1] > 180
        assert len(alpha.getcolors()) > 32
        assert first.tobytes() != pencil(first.size, status, 2).tobytes()
        pencil.cache_clear()
        assert first.tobytes() == pencil(first.size, status, 1).tobytes()
