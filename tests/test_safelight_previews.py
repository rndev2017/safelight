"""A preview belongs to the current request for a visible target."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from safelight_app.previews import PreviewQueue, preview_key
from safelight_app.roll import latest_settings

pytest_plugins = ("tests.safelight_fixtures",)


@pytest.fixture
def previews(qapp):
    jobs = []
    pool = Mock()
    pool.start.side_effect = jobs.append
    queue = PreviewQueue(pool=pool, budget=6)
    delivered = []

    def request(key, channel="left", error=False):
        def render():
            if error:
                raise ValueError(key)
            return key.encode()

        queue.request(channel, key, render, lambda data: delivered.append((channel, data)), delivered.append)

    def finish(i):
        jobs[i].run()
        qapp.processEvents()

    return queue, request, finish, jobs, delivered


def test_two_sides_share_work_and_evict_by_byte_size(previews):
    _, request, finish, jobs, delivered = previews
    request("same")
    request("same", "right")
    assert len(jobs) == 1
    finish(0)
    assert delivered == [("left", b"same"), ("right", b"same")]
    request("same")
    request("new")
    finish(1)
    request("same")
    assert len(jobs) == 3


@pytest.mark.parametrize("error", [True, False])
def test_stale_completions_and_intermediate_requests_are_discarded(previews, error):
    queue, request, finish, jobs, delivered = previews
    request("old", error=error)
    request("older")
    request("skip")
    request("next")
    assert len(jobs) == 2
    finish(1)
    assert len(jobs) == 3
    finish(2)
    finish(0)
    assert delivered == [("left", b"next")]
    request("fail", error=True)
    finish(3)
    request("fail")
    finish(4)
    assert delivered[-2:] == ["fail", ("left", b"fail")]
    request("late")
    with ThreadPoolExecutor(1) as pool:
        pool.submit(jobs[5].run).result()
    queue.cancel()
    request("late")
    finish(6)
    assert delivered.count(("left", b"late")) == 1


def test_source_revision_size_profile_and_print_are_part_of_key(edit_roll):
    from pathlib import Path

    row = edit_roll["frames"][5]
    saved = latest_settings(row)
    key = preview_key(row, saved, 580)
    assert key != preview_key(row, saved, 900)
    assert key != preview_key(row, dict(saved, m=True), 580)
    assert key != preview_key(edit_roll["frames"][6], saved, 580)
    row["config"]["icc_output_path"] = "other.icc"
    assert key != preview_key(row, saved, 580)
    del row["config"]["icc_output_path"]
    Path(row["asset"]["path"]).write_bytes(b"replacement")
    assert key != preview_key(row, saved, 580)


def test_cancel_releases_batch_before_next_candidate(previews, edit_roll):
    from concurrent.futures import CancelledError
    from unittest.mock import patch

    from safelight_engine import render_comparisons

    queue, *_ = previews
    row = edit_roll["frames"][5]

    def stop(*args, **kwargs):
        queue.cancel()
        return b"first", ""

    with patch("safelight_engine.ImageProcessor") as create:
        processor = create.return_value
        processor.process_export.side_effect = stop
        with pytest.raises(CancelledError):
            render_comparisons(row, [latest_settings(row)] * 25, cancelled=queue.cancelled)
        processor.process_export.assert_called_once()
        processor.cleanup.assert_called_once()
        assert not queue.cancelled()


def test_worker_returns_to_qt_and_closing_drops_queued_callbacks(qapp):
    from threading import Event, get_ident

    from PyQt6.QtCore import QEvent, QThreadPool
    from PyQt6.QtWidgets import QWidget

    owner = QWidget()
    pool = QThreadPool()
    queue = PreviewQueue(owner, pool=pool)
    main = get_ident()
    seen = []
    rendered = Event()

    def render():
        assert get_ident() != main
        rendered.set()
        return b"image"

    def ready(data):
        seen.append((get_ident(), data))

    queue.request("left", "a", render, ready, seen.append)
    assert rendered.wait(5)
    assert pool.waitForDone(5000)
    assert not seen
    qapp.processEvents()
    assert seen == [(main, b"image")]

    queue.request("left", "b", render, ready, seen.append)
    assert pool.waitForDone(5000)
    owner.deleteLater()
    qapp.sendPostedEvents(owner, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    assert seen == [(main, b"image")]


@pytest.mark.parametrize("field", ["icc_input_path", "icc_output_path"])
def test_replacing_a_profile_at_the_same_path_invalidates_the_preview(edit_roll, tmp_path, field):
    row = edit_roll["frames"][5]
    profile = tmp_path / "custom.icc"
    row["config"][field] = str(profile)
    profile.write_bytes(b"first")
    saved = latest_settings(row)
    first = preview_key(row, saved, 580)
    profile.write_bytes(b"replacement")
    assert first != preview_key(row, saved, 580)


@pytest.mark.parametrize("latest", ["tone", "other"])
def test_slow_grid_releases_processor_before_the_latest_grid_starts(previews, latest):
    queue, _, finish, jobs, delivered = previews
    order = []

    def submit(key, render):
        queue.request_batch(key, render, delivered.append, delivered.append)

    def replacement(*, cancelled):
        assert not cancelled()
        order.append("start")
        return [b"new"]

    def slow(*, cancelled):
        submit("color", replacement)
        submit(latest, replacement)
        assert len(jobs) == 1
        assert cancelled()
        order.append("cleanup")
        raise RuntimeError("stale")

    submit("tone", slow)
    finish(0)
    assert len(jobs) == 2
    finish(1)
    assert order == ["cleanup", "start"]
    assert delivered == [[b"new"]]


def test_queued_grid_can_be_replaced_before_it_runs(previews):
    queue, _, finish, jobs, delivered = previews
    skipped = Mock()
    queue.request_batch("tone", skipped, delivered.append, delivered.append)
    queue.request_batch("color", lambda **_: [b"new"], delivered.append, delivered.append)
    assert len(jobs) == 1
    finish(0)
    finish(1)
    skipped.assert_not_called()
    assert delivered == [[b"new"]]


def test_history_shares_initial_sides_and_discards_requests_on_close(editor, safelight, monkeypatch, qapp, save_roll):
    from PyQt6.QtWidgets import QComboBox

    jobs = []
    pool = Mock()
    pool.start.side_effect = jobs.append
    monkeypatch.setattr(safelight, "PreviewQueue", lambda parent, **kw: PreviewQueue(parent, pool=pool))
    editor.edit(5)

    def inspect(dialog):
        assert len(jobs) == 1
        assert len(dialog.findChildren(QComboBox)) == 2
        dialog.reject()

    monkeypatch.setattr(safelight.SafelightDialog, "exec", inspect)
    editor.history()
    renderer = editor.editor.live.renderer
    renderer.render.reset_mock()
    jobs[0].run()
    qapp.processEvents()
    renderer.render.assert_not_called()
    save_roll.assert_not_called()
