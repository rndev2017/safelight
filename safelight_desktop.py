"""Safelight desktop beta. All processing is in-process through NegPy."""
# ruff: noqa: E402 -- isolate NegPy storage before its first import

import os
import sys
import re
import json
import uuid
import random
import traceback
from pathlib import Path
from dataclasses import replace
from datetime import datetime
from io import BytesIO
from math import ceil
from functools import partial

ROOT = Path(os.environ.get("SAFELIGHT_HOME", Path.home() / "Library" / "Application Support" / "Safelight"))
ROOT.mkdir(parents=True, exist_ok=True)
os.environ["NEGPY_USER_DIR"] = str(ROOT / "engine")
from PyQt6.QtCore import QEvent, Qt, QThread, pyqtSignal, QTimer, QSize, QLockFile
from PyQt6.QtGui import QPixmap, QIcon, QFontDatabase, QImage, QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QMenuBar,
    QMenu,
    QLabel,
    QPushButton,
    QScrollArea,
    QFileDialog,
    QMessageBox,
    QDialog,
    QDialogButtonBox,
    QComboBox,
    QCheckBox,
    QSlider,
    QInputDialog,
    QProgressBar,
    QSizePolicy,
)
from PIL import Image, ImageDraw, ImageFont, ImageOps
from safelight_engine import prepare, render
from safelight_feedback import FeedbackDialog, FeedbackHistory, load_reports, show_toast
from safelight_archive import ProofProgress, set_unloaded, unloaded_keys
from safelight_import import RollDialog
from negpy.desktop.view.confirm import confirm_action
from negpy.desktop.view.styles import templates
from safelight_view import ART, FEEDBACK_INSET, FEEDBACK_SIZE, PAPER, RULE, SECONDARY, EmptyArchive, feedback_button, import_button
from negpy.desktop.view.keyboard_shortcuts import bind_safelight_actions
from negpy.desktop.view.shortcut_registry import REGISTRY, SAFELIGHT_ACTIONS
from negpy.kernel.system.i18n import tr
from negpy.domain.models import WorkspaceConfig
from negpy.services.export.contact_sheet_roll import SheetFrame
from negpy.infrastructure.loaders.constants import SUPPORTED_RAW_EXTENSIONS
from negpy.features.exposure.papers import profiles_for_mode
from negpy.kernel.image.logic import calculate_file_hash

HERE = Path(__file__).resolve().parent
CENTER = Qt.AlignmentFlag.AlignCenter
BASE = dict(values=[0] * 5, q=0, m=False, paper="neutral", sharp=25, vignette=0, glow=0)


def atomic(path, data):
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def stamp():
    return datetime.now().isoformat(timespec="seconds")


def version(name, values):
    return dict(name=name, time=stamp(), settings=values)


def files_at(folder):
    return sorted(
        (p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in SUPPORTED_RAW_EXTENSIONS),
        key=lambda p: [(1, int(s)) if s.isdigit() else (0, s.lower()) for s in re.split(r"(\d+)", p.name)],
    )


def ingest(folder, meta, progress):
    paths = files_at(folder)
    if not paths:
        raise ValueError("No supported negative scans in this folder.")
    progress(ProofProgress(0, len(paths)))
    frames = prepare(paths, meta["bw"], meta["crop"])
    project: dict = dict(**meta, folder=str(folder), key=uuid.uuid4().hex, frames=[], cursor=0)
    dest = ROOT / "rolls" / project["key"]
    dest.mkdir(parents=True)
    completed = 0
    for i, f in enumerate(frames):
        row = dict(asset=f.asset, config=f.config.to_dict(), status="", note="", history=[version("Original proof", BASE)])
        try:
            output = dest / f"{i}.jpg"
            atomic(output, render(f))
        except Exception as ex:
            row["error"] = str(ex)
        else:
            completed += 1
            progress(ProofProgress(completed, len(frames), output if completed == 1 else None))
        project["frames"].append(row)
    if all("error" in f for f in project["frames"]):
        raise RuntimeError(project["frames"][0]["error"])
    atomic(dest / "roll.json", json.dumps(project).encode())
    return project


def develop(row, v, edge):
    asset = row["asset"]
    if calculate_file_hash(asset["path"]) != asset["hash"]:
        raise ValueError("The source scan has changed. Reimport the folder as a new roll.")
    cfg = WorkspaceConfig.from_flat_dict(dict(row["config"]))
    cfg = replace(
        cfg,
        exposure=replace(cfg.exposure, paper_profile=v["paper"]),
        lab=replace(cfg.lab, sharpen=v["sharp"] / 100, glow_amount=v["glow"] / 100),
        finish=replace(cfg.finish, vignette_stops=v["vignette"] / 100),
    )
    return render(SheetFrame(asset, cfg), v["values"], edge, v["q"], v["m"])


def proof(r, i, size, mark=False):
    row = r["frames"][i]
    path = ROOT / "rolls" / r["key"] / f"{i}.jpg"
    if not path.exists():
        return Image.new("RGB", size, "#493b38")
    im = Image.open(path).convert("RGB")
    v = row["history"][-1]["settings"]
    if v["m"]:
        im = ImageOps.mirror(im)
    im = im.rotate(-90 * v["q"], expand=True)
    im.thumbnail(size)
    if mark and row["status"]:
        w, h = im.size
        pen = ImageDraw.Draw(im)
        rng = random.Random(i)
        n = max(2, min(w, h) // 70)
        for _ in range(5):
            a, b, c, d = [rng.randrange(n) for _ in range(4)]
            pts = [(a, b), (w - 1 - c, a), (w - 1 - b, h - 1 - c), (d, h - 1 - d)]
            color = rng.choice(["#ff503a", "#f33622", "#ff6746"])
            if row["status"] == "keep":
                pen.line(pts + [pts[0]], color, max(1, n // 2))
            else:
                for j in [0, 1]:
                    pen.line((pts[j], pts[j + 2]), color, max(1, n // 2))
    return im


def pdf(r, indices, marks):
    pages = []

    def font(n):
        return ImageFont.truetype(str(HERE / "Newsreader.ttf"), n)

    for start in range(0, len(indices), 36):
        page = Image.new("RGB", (2550, 3300), "#faf8f3")
        d = ImageDraw.Draw(page)
        d.text((108, 80), r["title"][:39], font=font(96), fill="#222222")
        d.text((110, 225), "   /   ".join([r["film"], r["camera"], r["date"]])[:82], font=font(43), fill="black")
        d.line((110, 310, 2440, 310), fill="#444444", width=3)
        for j, i in enumerate(indices[start : start + 36]):
            x, y = 110 + j % 6 * 390, 365 + j // 6 * 455
            im = proof(r, i, (370, 370), marks)
            page.paste(im, (x + (370 - im.width) // 2, y + (370 - im.height) // 2))
            d.text((x, y + 380), f"{i + 1:02}" + ("   Missing" if "error" in r["frames"][i] else ""), font=font(35), fill="#222222")
        d.text((110, 3160), f"Safelight    /    {start // 36 + 1} of {ceil(len(indices) / 36)}", font=font(38), fill="black")
        pages.append(page)
    stream = BytesIO()
    pages[0].save(stream, "PDF", resolution=300, quality=95, save_all=True, append_images=pages[1:])
    return stream.getvalue()


class Task(QThread):
    progress = pyqtSignal(object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.error = None

    def run(self):
        try:
            self.result = self.fn(self.progress.emit)
        except Exception:
            self.error = traceback.format_exc()


def button(text, action, style=""):
    b = QPushButton(text)
    b.setObjectName(style)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda checked=False: action())
    return b


def label(text, style=""):
    a = QLabel(str(text))
    a.setIndent(0)
    a.setTextFormat(Qt.TextFormat.PlainText)
    a.setObjectName(style)
    return a


def pix(im):
    raw = im.convert("RGB").tobytes()
    return QPixmap.fromImage(QImage(raw, im.width, im.height, im.width * 3, QImage.Format.Format_RGB888).copy())


def line(layout, *items):
    box = QHBoxLayout()
    for item in items:
        if item is None:
            box.addStretch()
        else:
            box.addWidget(item)
    layout.addLayout(box)
    return box


class Photo(QLabel):
    def __init__(self, p):
        super().__init__()
        self.setAlignment(CENTER)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumSize(160, 120)
        self.show_photo(p)

    def show_photo(self, p):
        self.original = p
        self.setPixmap(p.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        self.show_photo(self.original)


def scroll(layout):
    area = QScrollArea()
    area.setWidgetResizable(True)
    w = QWidget()
    area.setWidget(w)
    layout.addWidget(area, 1)
    grid = QGridLayout(w)
    grid.setContentsMargins(0, 0, 0, 0)
    return grid


def confirm(dialog, layout, ok):
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ok)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return dialog.exec()


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Safelight   /   Film archive")
        self.resize(1260, 860)
        self.setMinimumSize(900, 650)
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(34, 20, 34, 20)
        self.busy = False
        self.page = None
        self.r: dict = {}
        self.menus = QMenuBar(self)
        self.menus.setNativeMenuBar(True)
        self.outer.setMenuBar(self.menus)
        feedback_menu = self.menus.addMenu(tr("Feedback"))
        feedback_menu.addAction(tr("New Feedback…")).triggered.connect(self.report)
        self.reports_action = feedback_menu.addAction(tr("View All Feedback…"))
        bind_safelight_actions({"safelight_history": (self.reports_action, self.show_reports)})
        feedback_menu.aboutToShow.connect(self.update_report_count)
        self.message = label("", "mono")
        self.outer.addWidget(self.message)
        self.feedback = feedback_button(self)
        bind_safelight_actions({"safelight_feedback": (self.feedback, self.report)})
        QApplication.instance().installEventFilter(self)
        self.archive()

    def resizeEvent(self, event):
        self.feedback.move(self.width() - FEEDBACK_SIZE - FEEDBACK_INSET, self.height() - FEEDBACK_SIZE - FEEDBACK_INSET)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and isinstance(obj, QWidget):
            dialog = obj.window()
            if isinstance(dialog, QDialog) and not isinstance(dialog, FeedbackDialog) and dialog.parentWidget() is self:
                if QKeySequence(event.keyCombination()) == self.feedback.shortcut():
                    self.report()
                    return True
        return False

    def update_report_count(self):
        try:
            total = len(load_reports(ROOT))
        except (ValueError, OSError):
            self.reports_action.setText(tr("View All Feedback…"))
        else:
            self.reports_action.setText(tr("View All Feedback…") + f"  ({total})")

    def show_reports(self):
        try:
            reports = load_reports(ROOT)
        except (ValueError, OSError):
            QMessageBox.warning(self, tr("Feedback"), tr("Could not read feedback.json."))
            return
        dialog = FeedbackHistory(self, ROOT, reports, repo=None)
        dialog.exec()
        dialog.deleteLater()

    def report(self):
        target = QApplication.activeModalWidget() or self
        if isinstance(target, FeedbackDialog):
            return
        shot = target.grab().toImage()
        frame = None if self.mode == "Archive" else self.i + 1
        dialog = FeedbackDialog(target, shot, ROOT, self.mode, frame, repo=None)
        if dialog.exec():
            show_toast(target, tr("Saved feedback"))
            if isinstance(target, FeedbackHistory):
                target.refresh()
        dialog.deleteLater()

    def closeEvent(self, e):
        if self.busy:
            show_toast(self, tr("Wait for processing to finish."))
            e.ignore()
        else:
            e.accept()

    def work(self, text, fn, done, *, on_progress=None):
        if self.busy:
            return
        self.busy = True
        if on_progress is None:
            self.page.setEnabled(False)
            self.message.show()
            self.message.setText(text)
        self.worker = Task(fn)
        self.worker.progress.connect(on_progress or self.message.setText)

        def finish():
            self.busy = False
            self.page.setEnabled(True)
            self.message.clear()
            if self.mode == "Archive":
                self.message.hide()
            if self.worker.error:
                if on_progress is not None:
                    self.archive()
                (ROOT / "last-error.log").write_text(self.worker.error)
                QMessageBox.warning(
                    self, "Safelight", self.worker.error.strip().splitlines()[-1] + "\nSee last-error.log in the Safelight data folder."
                )
            else:
                done(self.worker.result)

        self.worker.finished.connect(finish)
        self.worker.start()

    def setup_page(self, mode):
        self.mode = mode
        if self.page:
            self.page.hide()
            self.page.deleteLater()
        self.page = QWidget()
        self.page.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.page.setFocus()
        self.outer.addWidget(self.page, 1)
        self.feedback.raise_()
        self.message.setVisible(mode != "Archive")
        content = QVBoxLayout(self.page)
        content.setContentsMargins(0, 0, 0, 0 if mode == "Archive" else FEEDBACK_SIZE + FEEDBACK_INSET)
        content.setSpacing(15)
        brand = label("Safelight", "brand")
        if mode == "Archive":
            top = QGridLayout()
            top.setColumnStretch(0, 1)
            top.setColumnStretch(2, 1)
            top.addWidget(brand, 0, 0, Qt.AlignmentFlag.AlignLeft)
            title = label(tr("Roll Archive").upper(), "mono")
            title.setStyleSheet(f"color:{SECONDARY}")
            top.addWidget(title, 0, 1)
            content.addLayout(top)
            rule = QWidget()
            rule.setFixedHeight(1)
            rule.setStyleSheet(f"background:{RULE}")
            content.addWidget(rule)
        else:
            top = line(content, brand, label("    /    " + mode.upper(), "mono"), None)
            top.addWidget(button("All rolls", self.archive))
            top.addWidget(button("Roll info", lambda: self.metadata(None)))
            if mode != "Contact sheet":
                top.addWidget(button("Contact sheet", self.sheet))
            top.addWidget(button("Export ↗", self.export, "edge"))
        self.content = content

    def archive(self, pending=None):
        self.setup_page("Archive")
        paths = sorted((ROOT / "rolls").glob("*/roll.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not paths and not pending:
            self.content.addWidget(EmptyArchive(self.new), 1)
            return
        try:
            hidden = unloaded_keys(ROOT)
        except (ValueError, OSError):
            hidden = set()
            QMessageBox.warning(self, tr("Roll Archive"), tr("Could not read unloaded.json."))
        loaded = [p for p in paths if p.parent.name not in hidden]
        removed = [p for p in paths if p.parent.name in hidden]
        add = import_button(self.new)
        add.setEnabled(not pending)
        bar = line(self.content, label(tr("All rolls"), "title"), None)
        if removed:
            restore = templates.labeled_action("", tr("Restore") + f" ({len(removed)})", "")
            restore.setEnabled(not pending)
            bind_safelight_actions({"safelight_restore": (restore, partial(self.restore_menu, restore, removed))})
            bar.addWidget(restore)
        bar.addWidget(add)
        if not loaded and not pending:
            self.content.addWidget(label(tr("No rolls loaded"), "brand"))
            self.content.addStretch()
            return
        grid = scroll(self.content)
        grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        grid.setSpacing(24)
        if pending:
            grid.addWidget(self.import_card(pending), 0, 0)
        for j, path in enumerate(loaded, start=int(bool(pending))):
            r = json.loads(path.read_text())
            frames = r["frames"]
            k = sum(x["status"] == "keep" for x in frames)
            u = sum(not x["status"] for x in frames)
            panel = QWidget()
            panel.setFixedWidth(360)
            col = QVBoxLayout(panel)
            b = button("", partial(self.open_roll, r), "tile")
            b.setEnabled(not pending)
            first = next((i for i, frame in enumerate(frames) if "error" not in frame), 0)
            b.setIcon(QIcon(pix(proof(r, first, (640, 420)))))
            b.setIconSize(QSize(310, 200))
            col.addWidget(b)
            unload = templates.labeled_action("", tr("Unload…"), "")
            unload.setEnabled(not pending)
            bind_safelight_actions({"safelight_unload": (unload, partial(self.unload, path.parent.name, r["title"]))})
            title = label(r["title"], "brand")
            title.setWordWrap(True)
            line(col, title, None, unload)
            info = label("   /   ".join(filter(None, (r["film"], r["camera"]))), "mono")
            info.setWordWrap(True)
            col.addWidget(info)
            col.addWidget(label(tr("{total} frames · {kept} keepers · {left} unreviewed", total=len(frames), kept=k, left=u)))
            col.addStretch()
            grid.addWidget(panel, j // 2, j % 2, Qt.AlignmentFlag.AlignTop)

    def unload(self, key, title):
        if not self.busy and confirm_action(
            self,
            tr("Unload"),
            tr("Unload “{title}”?", title=title),
            tr("Unload"),
            tr("This removes the roll from Safelight. Your scans, proofs and edits stay on disk."),
            destructive=False,
            default_cancel=True,
        ):
            self.set_visibility(key, True)

    def restore_menu(self, button, paths):
        menu = QMenu(self)
        for path in paths:
            r = json.loads(path.read_text())
            name = r["title"] + " · " + (r.get("date") or Path(r["folder"]).name)
            menu.addAction(name.replace("&", "&&")).setData(path.parent.name)
        selected = menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
        if selected:
            self.set_visibility(selected.data(), False)
        menu.deleteLater()

    def set_visibility(self, key, unloaded):
        try:
            set_unloaded(ROOT, key, unloaded)
        except (ValueError, OSError):
            QMessageBox.warning(self, tr("Roll Archive"), tr("Could not save unloaded.json."))
            return
        if unloaded and self.r.get("key") == key:
            self.r = {}
        self.archive()
        show_toast(self, tr("Roll unloaded") if unloaded else tr("Roll restored"))

    def import_card(self, meta):
        panel = QWidget()
        panel.setFixedWidth(360)
        col = QVBoxLayout(panel)
        self.cover = label("")
        self.cover.setAlignment(CENTER)
        self.cover.setFixedSize(340, 216)
        self.cover.setStyleSheet(f"background:{RULE};border-radius:8px")
        col.addWidget(self.cover)
        title = label(meta["title"], "brand")
        title.setWordWrap(True)
        col.addWidget(title)
        info = label("   /   ".join(filter(None, (meta["film"], meta["camera"]))), "mono")
        info.setWordWrap(True)
        col.addWidget(info)
        self.phase = label(tr("Checking scans"))
        self.count = label("", "mono")
        line(col, self.phase, None, self.count)
        self.meter = QProgressBar()
        self.meter.setRange(0, 0)
        self.meter.setTextVisible(False)
        self.meter.setStyleSheet(f"QProgressBar::chunk {{background:{PAPER}}}")
        col.addWidget(self.meter)
        col.addStretch()
        return panel

    def proof_progress(self, state):
        if state.done:
            self.phase.setText(tr("Preparing proofs"))
            self.count.setText(tr("{done} of {total}", done=state.done, total=state.total))
            self.meter.setRange(0, state.total)
            self.meter.setValue(state.done)
        if state.cover:
            image = QPixmap(str(state.cover))
            self.cover.setPixmap(
                image.scaled(self.cover.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )

    def import_roll(self, path, meta):
        self.archive(pending=meta)
        self.work("", partial(ingest, path, meta), self.open_roll, on_progress=self.proof_progress)

    def new(self):
        folder = QFileDialog.getExistingDirectory(self, "Select one roll of negatives")
        if folder:
            self.metadata(Path(folder))

    def metadata(self, path):
        dialog = RollDialog(self, path, self.r)
        if dialog.exec():
            result = dialog.values()
            if path:
                self.import_roll(path, result)
            else:
                self.r.update(result)
                self.save()
                self.sheet()
        dialog.deleteLater()

    def save(self):
        atomic(ROOT / "rolls" / self.r["key"] / "roll.json", json.dumps(self.r).encode())

    def open_roll(self, r):
        self.r = r
        self.i = r["cursor"]
        self.undo = []
        self.recent = None
        self.selected = set()
        self.filter = "All"
        self.review()

    @property
    def rows(self):
        return self.r["frames"]

    @property
    def row(self):
        return self.rows[self.i]

    @property
    def settings(self):
        return self.row["history"][-1]["settings"]

    def remaining(self):
        return [i for i, f in enumerate(self.rows) if not f["status"] and "error" not in f]

    def review(self):
        todo = self.remaining()
        if not todo:
            self.filter = "All"
            return self.sheet()
        self.i = self.i if self.i in todo else todo[0]
        self.r["cursor"] = self.i
        self.save()
        self.setup_page("Review")
        content = self.content
        n = len(self.rows)
        line(content, label(self.r["title"], "brand"), None, label(f"FRAME  {self.i + 1:02} / {n:02}     ·     {len(todo)} LEFT", "mono"))
        progress = QProgressBar()
        progress.setRange(0, n)
        progress.setValue(sum(bool(f["status"]) for f in self.rows))
        progress.setTextVisible(False)
        content.addWidget(progress)
        self.picture = Photo(pix(proof(self.r, self.i, (1600, 1600))))
        content.addWidget(self.picture, 1)
        self.orientation(content)
        line(
            content,
            button("Undo   Z", self.revert),
            None,
            button("Reject   X", lambda: self.decide("reject"), "edge"),
            button("Keep   K", lambda: self.decide("keep"), "primary"),
            None,
            button("Skip →", self.skip),
        )
        self.note_bar()

    def skip(self):
        todo = self.remaining()
        if self.i == todo[-1]:
            self.sheet()
        else:
            self.i = todo[todo.index(self.i) + 1]
            self.review()

    def orientation(self, content):
        line(
            content,
            None,
            button("↶   Left   [", lambda: self.turn(-1)),
            button("↷   Right   ]", lambda: self.turn(1)),
            button("Flip horizontal", lambda: self.turn(0)),
            button("Flip vertical", lambda: self.turn(2)),
            None,
        )

    def turn(self, n):
        for i in self.selected if self.mode == "Contact sheet" and self.selected else [self.i]:
            row = self.rows[i]
            v = dict(row["history"][-1]["settings"])
            if n in (0, 2):
                v.update(q=(n - v["q"]) % 4, m=not v["m"])
            else:
                v.update(q=(v["q"] + n) % 4)
            row["history"].append(version({-1: "Rotate left", 1: "Rotate right", 0: "Flip horizontal", 2: "Flip vertical"}[n], v))
        self.save()
        if self.mode == "Review":
            self.review()
        elif self.mode == "Darkroom":
            self.update_photo()
        else:
            self.focus_frame(self.i)

    def decide(self, flag):
        self.undo.append((self.i, self.row["status"]))
        self.row["status"] = flag
        self.recent = self.i if flag == "reject" else None
        self.save()
        if self.mode == "Review":
            self.review()
        else:
            self.focus_frame(self.i)

    def revert(self):
        if self.undo:
            self.i, old = self.undo.pop()
            self.row["status"] = old
            self.recent = None
            self.save()
            if not self.row["status"]:
                self.review()
            else:
                self.sheet()

    def note_bar(self):
        if self.recent is not None:
            line(
                self.content,
                None,
                label(f"Frame {self.recent + 1:02} rejected", "mono"),
                button("Rejection note   N", partial(self.note, self.recent), "edge"),
                None,
            )

    def note(self, i):
        f = self.rows[i]
        value, ok = QInputDialog.getMultiLineText(self, "Rejection note", f"Frame {i + 1:02} · Why did you pass?", f["note"])
        if ok:
            f["note"] = value
            self.save()

    def sheet(self):
        self.setup_page("Contact sheet")
        content = self.content
        keep = [i for i, f in enumerate(self.rows) if f["status"] == "keep"]
        row = line(content, label(self.r["title"], "title"), None)
        if self.remaining():
            row.addWidget(button("Resume review", self.review, "edge"))
        if keep:
            row.addWidget(button(f"Edit {len(keep)} keepers →", lambda: self.edit(keep[0], keep), "primary"))
        filters = line(content)
        self.visible = []
        for title, flag in [("All", None), ("Unreviewed", ""), ("Keepers", "keep"), ("Rejected", "reject")]:
            matching = [i for i, f in enumerate(self.rows) if flag is None or f["status"] == flag]
            if self.filter == title:
                self.visible = matching
            filters.addWidget(
                button(f"{title}   {len(matching)}", partial(self.filter_by, title), "active" if self.filter == title else "")
            )
        filters.addStretch()
        if self.visible and self.i not in self.visible:
            self.i = self.visible[0]
        self.selected.intersection_update(self.visible)
        line(
            content,
            label(f"{len(self.rows)} FRAMES   /   {len(self.remaining())} UNREVIEWED   /   {len(self.selected)} SELECTED", "mono"),
            None,
            button("Select all", self.select_all),
            button("Clear", self.clear_selection),
            button("Undo   Z", self.revert),
        )
        grid = scroll(content)
        grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.grid = grid
        self.sheet_area = grid.parentWidget().parentWidget().parentWidget()
        for j, i in enumerate(self.visible):
            f = self.rows[i]
            panel = QWidget()
            box = QVBoxLayout(panel)
            box.setContentsMargins(3, 3, 3, 3)
            b = button("", partial(self.focus_frame, i), "active" if i == self.i else "tile")
            b.setIcon(QIcon(pix(proof(self.r, i, (600, 400), True))))
            b.setIconSize(QSize(min(275, (self.width() - 220) // 4), 160))
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            box.addWidget(b)
            chk = QCheckBox(f"{i + 1:02}   " + ("Failed" if "error" in f else f["status"].capitalize()))
            chk.setChecked(i in self.selected)
            chk.clicked.connect(partial(self.toggle, i))
            line(
                box,
                chk,
                None,
                button("Note", partial(self.note, i)) if f["status"] == "reject" else label(""),
                button("Edit", partial(self.edit, i)) if "error" not in f else button("Retry", partial(self.retry, i)),
            )
            grid.addWidget(panel, j // 4, j % 4)
        if not self.visible:
            grid.addWidget(label("No frames in this view.", "brand"), 0, 0)
            return
        self.orientation(content)
        self.note_bar()
        line(
            content,
            None,
            label(f"FRAME {self.i + 1:02}", "mono"),
            button("Reject   X", lambda: self.decide("reject")),
            button("Clear mark", lambda: self.decide("")),
            button("Keep   K", lambda: self.decide("keep"), "edge"),
            None,
        )

    def filter_by(self, title):
        self.filter = title
        self.selected.clear()
        self.sheet()

    def toggle(self, i, on):
        if on:
            self.selected.add(i)
        else:
            self.selected.discard(i)
        self.focus_frame(i)

    def focus_frame(self, i):
        pos = self.sheet_area.verticalScrollBar().value()
        self.i = i
        self.sheet()
        area = self.sheet_area
        QTimer.singleShot(
            0, lambda: area.verticalScrollBar().setValue(pos) if area is self.sheet_area and self.mode == "Contact sheet" else None
        )

    def select_all(self):
        self.selected = set(self.visible)
        self.sheet()

    def clear_selection(self):
        self.selected.clear()
        self.sheet()

    def retry(self, i):
        def done(data):
            atomic(ROOT / "rolls" / self.r["key"] / f"{i}.jpg", data)
            self.rows[i].pop("error", None)
            self.save()
            self.sheet()

        self.work("Retrying…", lambda _: develop(self.rows[i], BASE, 1600), done)

    def edit(self, i, queue=None):
        self.i = i
        self.queue = queue or [i]
        self.setup_page("Darkroom")
        content = self.content
        line(
            content,
            button("←", lambda: self.step(-1)),
            label(f"FRAME {i + 1:02}   /   " + self.row["asset"]["name"], "mono"),
            button("→", lambda: self.step(1)),
            None,
            button("History & compare", self.history, "edge"),
            button("Show proof", self.baseline, "edge"),
        )
        stage = QHBoxLayout()
        content.addLayout(stage, 1)
        left = QVBoxLayout()
        stage.addLayout(left, 1)
        self.picture = Photo(pix(proof(self.r, i, (1600, 1600))))
        left.addWidget(self.picture, 1)
        self.orientation(left)
        controls = QWidget()
        area = QScrollArea()
        area.setFixedWidth(322)
        area.setWidgetResizable(True)
        area.setWidget(controls)
        stage.addWidget(area)
        col = QVBoxLayout(controls)
        col.setSpacing(9)
        col.addWidget(label("Print", "brand"))
        paper = QComboBox()
        for key, p in profiles_for_mode(self.row["config"]["process_mode"]):
            paper.addItem(p.label, key)
        paper.setCurrentIndex(max(0, paper.findData(self.settings["paper"])))
        paper.activated.connect(lambda _: self.change("Paper · " + paper.currentText(), dict(self.settings, paper=paper.currentData())))
        col.addWidget(paper)
        line(
            col,
            button("Test strip", lambda: self.options("Test strip"), "edge"),
            button("Pick better", lambda: self.options("Pick better"), "edge"),
        )
        if not self.r["bw"]:
            col.addWidget(button("Ring-around", lambda: self.options("Ring-around"), "edge"))

        def control(name, key, lo=-100, hi=100):
            val = self.settings["values"][key] if isinstance(key, int) else self.settings[key]
            txt = label(str(val), "mono")
            line(col, label(name), None, txt)
            s = QSlider(Qt.Orientation.Horizontal)
            s.setMinimumHeight(18)
            s.setRange(lo, hi)
            s.setValue(val)
            s.valueChanged.connect(lambda v: txt.setText(str(v)))

            def apply():
                v = dict(self.settings)
                if isinstance(key, int):
                    v["values"] = v["values"].copy()
                    v["values"][key] = s.value()
                else:
                    v[key] = s.value()
                self.change(name, v)

            s.sliderReleased.connect(apply)
            s.valueChanged.connect(lambda _: None if s.isSliderDown() or self.busy else apply())
            col.addWidget(s)

        control("Print density", 0)
        control("Contrast", 1)
        if not self.r["bw"]:
            control("Warmth", 2)
            control("Tint", 3)
        col.addWidget(label("Look", "brand"))
        if not self.r["bw"]:
            control("Color intensity", 4)
        control("Glow", "glow", 0)
        col.addWidget(label("Finish", "brand"))
        control("Sharpen", "sharp", 0)
        control("Vignette", "vignette")
        col.addStretch()
        col.addWidget(button("Save full-size JPEG", self.jpeg, "primary"))
        self.update_photo()

    def step(self, n):
        self.edit(self.queue[(self.queue.index(self.i) + n) % len(self.queue)], self.queue)

    def change(self, name, v):
        if v == self.settings:
            return
        self.row["history"].append(version(name, v))
        self.save()
        self.update_photo()

    def update_photo(self):
        self.showing = False
        for b in self.page.findChildren(QPushButton):
            if b.text() == "Show edit":
                b.setText("Show proof")
        if self.settings == BASE:
            self.picture.show_photo(pix(proof(self.r, self.i, (1600, 1600))))
            return

        def display(raw):
            p = QPixmap()
            p.loadFromData(raw)
            self.picture.show_photo(p)

        self.work("Rendering print…", lambda _: develop(self.row, self.settings, 1600), display)

    def baseline(self):
        if self.showing:
            self.update_photo()
            return
        self.showing = True
        self.picture.show_photo(pix(proof(self.r, self.i, (1600, 1600))))
        for b in self.page.findChildren(QPushButton):
            if b.text() == "Show proof":
                b.setText("Show edit")

    def options(self, name, base=None, step=0):
        base = base or self.settings
        choices = []

        def add(title, adjustments):
            vals = base["values"].copy()
            for key, delta in adjustments.items():
                vals[key] = max(-100, min(100, vals[key] + delta))
            choices.append((title, dict(base, values=vals)))

        rounds = 4 if self.r["bw"] else 6
        if name == "Pick better":
            axis = step % (rounds // 2)
            delta = 30 if step < rounds // 2 else 15
            for j, caption in enumerate(
                [["Lighter", "Current", "Darker"], ["Softer", "Current", "Harder"], ["Cooler", "Current", "Warmer"]][axis]
            ):
                add(caption, {axis: (j - 1) * delta})
        else:
            a, b = (0, 1) if name == "Test strip" else (2, 3)
            for vert in [30, 0, -30]:
                for horiz in [-30, 0, 30]:
                    add("Current" if not vert and not horiz else f"{horiz:+}   /   {vert:+}", {a: horiz, b: vert})

        def collect(progress):
            images = []
            for j, (_, v) in enumerate(choices):
                progress(f"{name}   ·   {j + 1} / {len(choices)}")
                images.append(develop(self.row, v, 580))
            return images

        def pick(images):
            d = QDialog(self)
            d.setWindowTitle(name)
            content = QVBoxLayout(d)
            content.addWidget(label(name, "brand"))
            content.addWidget(
                label(
                    {
                        "Test strip": "Density across   /   Contrast down from hard to soft",
                        "Ring-around": "Warmth across   /   Tint down from magenta to green",
                        "Pick better": f"Choose a print   ·   {step + 1} of {rounds}",
                    }[name],
                    "mono",
                )
            )
            grid = QGridLayout()
            content.addLayout(grid)
            height = min(180, (self.screenSize().height() - 240) // 3)
            for j, (title, v) in enumerate(choices):
                p = QPixmap()
                p.loadFromData(images[j])
                btn = button("", partial(d.done, j + 1), "edge")
                btn.setIcon(QIcon(p))
                btn.setIconSize(QSize(min(308, (self.screenSize().width() - 160) // 3), height))
                grid.addWidget(btn, 2 * (j // 3), j % 3)
                cap = label(title)
                cap.setAlignment(CENTER)
                grid.addWidget(cap, 2 * (j // 3) + 1, j % 3)
            ix = d.exec() - 1
            if ix < 0:
                return
            v = choices[ix][1]
            if name == "Pick better" and step + 1 < rounds:
                self.options(name, v, step + 1)
            elif v != self.settings:
                self.row["history"].append(version(name, v))
                self.save()
                self.edit(self.i, self.queue)

        self.work("Preparing comparisons…", collect, pick)

    def screenSize(self):
        return QApplication.primaryScreen().availableGeometry().size()

    def history(self):
        hist = self.row["history"]
        d = QDialog(self)
        d.setWindowTitle("Compare prints")
        d.resize(920, 570)
        content = QVBoxLayout(d)
        content.addWidget(label("Compare prints", "title"))
        boxes = [QComboBox(), QComboBox()]
        for b in boxes:
            b.addItems([f"V{j}   {v['name']}" for j, v in enumerate(hist)])
        boxes[1].setCurrentIndex(len(hist) - 1)
        line(content, *boxes)
        photos = [Photo(QPixmap(2, 2)), Photo(QPixmap(2, 2))]
        line(content, *photos)
        buttons = []

        def restore(j):
            index = boxes[j].currentIndex()
            self.row["history"].append(version(f"Restored V{index}", hist[index]["settings"]))
            self.save()
            d.accept()
            self.edit(self.i, self.queue)

        for j in range(2):
            buttons.append(button("Restore this version", partial(restore, j), "edge"))
        line(content, *buttons)

        def refresh():
            for b, p in zip(boxes, photos):
                try:
                    v = hist[b.currentIndex()]["settings"]
                    q = QPixmap()
                    q.loadFromData(develop(self.row, v, 900))
                    p.show_photo(q)
                except Exception as ex:
                    QMessageBox.warning(d, "Preview failed", str(ex))
                    return

        for box in boxes:
            box.activated.connect(lambda _: refresh())
        refresh()
        d.exec()

    def output(self, name, ext, fn):
        path, _ = QFileDialog.getSaveFileName(self, "Save print", str(Path.home() / "Pictures" / name), f"{ext.upper()} (*.{ext})")
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() != "." + ext:
            p = Path(str(p) + "." + ext)
            if p.exists():
                QMessageBox.warning(self, "File exists", "Choose a different name.")
                return
        if p.resolve() in [Path(f["asset"]["path"]).resolve() for f in self.rows]:
            QMessageBox.warning(self, "Original scan", "Choose another location to preserve your source scan.")
            return
        self.work("Saving " + p.name, lambda _: atomic(p, fn()), lambda _: self.message.setText("Saved   ·   " + str(p)))

    def jpeg(self):
        self.output(f"Safelight-{self.i + 1:02}.jpg", "jpg", lambda: develop(self.row, self.settings, 0))

    def export(self):
        d = QDialog(self)
        d.setWindowTitle("Export")
        content = QVBoxLayout(d)
        content.addWidget(label("Export", "title"))
        mode = QComboBox()
        mode.addItems(["Contact sheet · all frames", "Contact sheet · keepers only", "Selected frame · original-size JPEG"])
        content.addWidget(mode)
        mark = QCheckBox("Include grease-pencil marks on the sheet")
        mark.setChecked(True)
        content.addWidget(mark)
        mode.currentIndexChanged.connect(lambda i: mark.setEnabled(i != 2))
        content.addWidget(label("US Letter PDF    /    Up to 36 frames per page", "mono"))
        if not confirm(d, content, "Continue"):
            return
        if mode.currentIndex() == 2:
            return self.jpeg()
        ids = [i for i, f in enumerate(self.rows) if mode.currentIndex() == 0 or f["status"] == "keep"]
        if not ids:
            QMessageBox.information(self, "No keepers", "Mark at least one frame to make a keeper sheet.")
            return
        marks = mark.isChecked()
        self.output("Contact-sheet.pdf", "pdf", lambda: pdf(self.r, ids, marks))

    def keyPressEvent(self, e):
        if self.busy or self.mode == "Archive" or e.isAutoRepeat() or (self.mode == "Contact sheet" and not self.visible):
            return
        k = e.text().lower()
        if k in ("[", "]"):
            self.turn(1 if k == "]" else -1)
        elif self.mode == "Darkroom":
            if k == " ":
                self.baseline()
        elif k in ("x", "k"):
            self.decide("keep" if k == "k" else "reject")
        elif k == "n" and self.recent is not None:
            self.note(self.recent)
        elif k == "z":
            self.revert()
        elif e.key() == Qt.Key.Key_Right and self.mode == "Review":
            self.skip()
        elif e.key() == Qt.Key.Key_Escape:
            self.sheet()


def application():
    app = QApplication(sys.argv)
    REGISTRY.update(SAFELIGHT_ACTIONS)
    app.setApplicationName("Safelight")
    QFontDatabase.addApplicationFont(str(HERE / "Newsreader.ttf"))
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(ART / "icon.svg")))
    app.setStyleSheet("""
    QWidget {background:#171717;color:#ece7df;font-size:14px}
    QLabel#brand,QLabel#title {font:28px 'Newsreader';padding:5px 0 0}
    QLabel#title {font-size:43px}
    QLabel#mono {font:12px Menlo,monospace;color:#b9b4ae}
    QLabel#accent {color:#fb664e}
    QPushButton,QLineEdit,QComboBox,QTextEdit,QPlainTextEdit {padding:8px 10px;border-radius:4px;border:1px solid transparent}
    QLineEdit,QComboBox,QTextEdit,QPlainTextEdit,QPushButton#edge{border:1px solid #504c48;background:#20201f}
    QPushButton:hover {background:#353431} QPushButton#primary {background:#f1eadc;color:#191816;padding:10px 16px}
    QPushButton#active {border-color:#f1eadc} QScrollArea {border:0}
    QProgressBar {max-height:3px;background:#36332f;border:0} QProgressBar::chunk {background:#ff5945}
    QSlider::groove:horizontal {background:#605d55;height:3px} QSlider::handle:horizontal{background:#ede7dc;width:13px;margin:-5px 0;border-radius:6px}
    """)
    return app


if __name__ == "__main__":
    app = application()
    lock = QLockFile(str(ROOT / "desktop.lock"))
    if not lock.tryLock(0):
        sys.exit("Safelight is already running.")
    window = Window()
    window.show()
    sys.exit(app.exec())
