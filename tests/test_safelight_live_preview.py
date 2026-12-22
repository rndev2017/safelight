"""Continuous input, cancellation and serial rendering in the Darkroom."""

from concurrent.futures import CancelledError
from unittest.mock import Mock

import pytest
from PyQt6.QtCore import QObject
from PyQt6.QtGui import QImage

from safelight_app import live_preview
from safelight_app.previews import PreviewQueue
from safelight_app.roll import latest_settings
from safelight_engine import adjust

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.fixture
def stream(qapp, monkeypatch, edit_roll):
    owner = QObject()
    jobs = []
    pool = Mock()
    pool.start.side_effect = jobs.append
    monkeypatch.setattr(live_preview, "render_pool", lambda: pool)
    renderer = Mock()
    renderer.render.side_effect = lambda _, saved, edge: str(saved["values"][0]).encode()
    renderer.prepare.return_value = None
    monkeypatch.setattr(live_preview, "LiveRenderer", lambda: renderer)
    live = live_preview.LivePreview(owner)
    row = edit_roll["frames"][0]
    delivered = []
    errors = []

    def request(density, edge=960):
        saved = adjust(row, latest_settings(row), density=density)
        live.request(row, saved, edge, lambda data, latest: delivered.append((data, latest)), errors.append)

    def finish():
        job = jobs.pop(0)
        if callable(job):
            job()
        else:
            job.run()
        qapp.processEvents()

    yield live, row, jobs, request, finish, delivered, errors
    live.close()


def test_drag_delivers_intermediate_frames_and_skips_obsolete_requests(stream):
    live, _, jobs, request, finish, delivered, errors = stream
    request(1)
    request(2)
    request(3)
    assert len(jobs) == 1
    finish()
    assert delivered == [(b"1", False)]
    assert len(jobs) == 1
    request(4)
    request(5, 1600)
    finish()
    finish()
    assert delivered == [(b"1", False), (b"3", False), (b"5", True)]
    assert not live.busy and not jobs and not errors
    request(5, 1600)
    assert not jobs and not live.busy
    assert delivered[-1] == (b"5", True)


def test_requests_during_the_initial_decode_coalesce_and_reset_invalidates_a_drag(stream):
    live, row, jobs, request, finish, delivered, errors = stream
    live.prepare(row, latest_settings(row))
    request(1)
    request(2)
    finish()
    assert live.busy and not delivered and len(jobs) == 1
    live.reset()
    request(4, 1600)
    finish()
    assert not delivered
    finish()
    assert delivered == [(b"4", True)] and not errors
    assert [call.args[1]["values"][0] for call in live.renderer.render.call_args_list] == [2, 4]


def test_duplicate_request_and_stale_failure_do_not_block_the_new_print(stream):
    live, _, jobs, request, finish, delivered, errors = stream
    live.renderer.render.side_effect = [ValueError("stale"), b"current", ValueError("broken")]
    request(1)
    request(2)
    finish()
    request(2)
    finish()
    assert not jobs and not errors
    assert delivered == [(b"current", True)]
    request(3)
    finish()
    assert errors == ["broken"]
    assert not live.busy


def test_frame_change_cancels_waiting_work_and_closes_the_renderer_on_its_pool(stream):
    live, _, jobs, request, finish, delivered, errors = stream
    request(1)
    request(2)
    live.close()
    live.close()
    finish()
    live.renderer.render.assert_not_called()
    live.renderer.close.assert_not_called()
    finish()
    live.renderer.close.assert_called_once()
    assert not jobs and not delivered and not errors


def test_comparison_cancellation_stops_before_the_next_choice(stream):
    live, row, *_ = stream
    saved = latest_settings(row)
    with pytest.raises(CancelledError):
        live.comparisons(row, [saved] * 25, 1100, cancelled=lambda: live.renderer.render.called)
    live.renderer.render.assert_called_once_with(row, saved, 1100)


def test_cache_counts_image_bytes_in_a_grid(qapp):
    image = QImage(20, 30, QImage.Format.Format_RGB888)
    queue = PreviewQueue(budget=image.sizeInBytes() * 2)
    queue._remember("a", [image, image])
    assert queue._bytes == image.sizeInBytes() * 2
    queue._remember("b", image)
    assert list(queue._cache) == ["b"]
    assert queue._bytes == image.sizeInBytes()
