import json
from pathlib import Path

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest

from safelight_feedback import Markup, save_report
from safelight_view import ANNOTATION


def screenshot():
    image = QImage(1200, 600, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.black)
    image.setDevicePixelRatio(2)
    return image


def test_mark_follows_the_image_across_aspect_ratios_and_retina(qapp):
    source = screenshot()
    canvas = Markup(source)
    canvas.resize(600, 600)
    canvas.show()
    qapp.processEvents()
    point = canvas.target().center().toPoint()
    point.setY(point.y() - 75)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=point)
    canvas.resize(800, 200)
    qapp.processEvents()
    result = canvas.annotated()
    assert result.size() == source.size()
    assert result.pixelColor(600, 150) == QColor(ANNOTATION)
    assert source.pixelColor(600, 150) == QColor(Qt.GlobalColor.black)
    canvas.undo()
    assert canvas.annotated().pixelColor(600, 150) == QColor(Qt.GlobalColor.black)
    canvas.close()


@pytest.mark.parametrize("contents", [b"{", b"{}", b"null", b"\\xff"])
def test_unreadable_feedback_is_never_replaced(tmp_path, contents):
    index = tmp_path / "feedback.json"
    index.write_bytes(contents)
    with pytest.raises(ValueError):
        save_report(tmp_path, screenshot(), "Test", "Archive", None)
    assert index.read_bytes() == contents
    assert not (tmp_path / "feedback").exists()


def test_failed_index_write_keeps_prior_report_and_only_its_screenshot(tmp_path, monkeypatch):
    index = save_report(tmp_path, screenshot(), "First", "Review", 3)
    previous = index.read_bytes()
    (report,) = json.loads(previous)
    original = tmp_path / report["screenshot"]

    def no_space(self, target):
        raise OSError("No space")

    monkeypatch.setattr(Path, "replace", no_space)
    with pytest.raises(OSError):
        save_report(tmp_path, screenshot(), "Second", "Review", 6)
    assert index.read_bytes() == previous
    assert set(tmp_path.rglob("*")) == {index, original.parent, original}


def test_history_reads_only_the_reports_own_screenshot(tmp_path):
    from safelight_feedback import load_reports, report_image

    assert load_reports(tmp_path) == []
    save_report(tmp_path, screenshot(), "Archive", "Archive", None)
    (report,) = load_reports(tmp_path)
    assert report_image(tmp_path, report).size() == screenshot().size()
    shot = tmp_path / report["screenshot"]
    different = tmp_path / "other.png"
    shot.rename(different)
    assert report_image(tmp_path, report).isNull()
    assert report_image(tmp_path, dict(report, screenshot="../other.png")).isNull()
    shot.symlink_to(different)
    assert report_image(tmp_path, report).isNull()
