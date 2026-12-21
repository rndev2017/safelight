"""Safelight desktop beta. All processing is in-process through NegPy."""
# ruff: noqa: E402 -- isolate NegPy storage before its first import

import os
import hashlib
import sys
import json
import uuid
import safelight_marks
import traceback
from pathlib import Path
from dataclasses import replace
from datetime import datetime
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
    QLabel,
    QPushButton,
    QScrollArea,
    QFileDialog,
    QMessageBox,
    QDialog,
    QComboBox,
    QSlider,
    QProgressBar,
    QSizePolicy,
)
from PIL import Image, ImageOps
from safelight_engine import prepare, render
from safelight_feedback import FeedbackDialog, FeedbackHistory, load_reports, show_toast
from safelight_archive import PendingRoll, ProofProgress, delete_unloaded, files_at, scan_subfolders, set_unloaded, unloaded_keys
from safelight_import import RollDialog
import safelight_review as review_ui
from negpy.desktop.view.styles import templates
from safelight_view import ART, FEEDBACK_INSET, FEEDBACK_SIZE, PAPER, RULE, SECONDARY, EmptyArchive, feedback_button, import_button
from negpy.desktop.view.keyboard_shortcuts import bind_safelight_actions, safelight_shortcut
from negpy.desktop.view.shortcut_registry import REGISTRY, SAFELIGHT_ACTIONS
from negpy.kernel.system.i18n import tr
from negpy.domain.models import WorkspaceConfig
from negpy.services.export.contact_sheet_roll import SheetFrame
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


def ingest(folder, meta, progress):
    paths = files_at(folder)
    if not paths:
        raise ValueError(tr("No supported scans found."))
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
            data = render(f)
            atomic(output, data)
            row["proof_sha256"] = hashlib.sha256(data).hexdigest()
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
        ink = safelight_marks.pencil(im.size, row["status"], i)
        im.paste(ink, mask=ink)
    return im


def pdf(r, indices, marks):
    from safelight_print import ContactPrint

    return ContactPrint(r, proof, indices=indices, marks=marks).pdf()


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
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(160, 120)
        self.show_photo(p)

    def sizeHint(self):
        return self.minimumSize()

    def show_photo(self, p):
        self.original = p
        self.setPixmap(p.scaled(self.contentsRect().size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        self.show_photo(self.original)


class ArchiveGrid(QScrollArea):
    CARD_WIDTH = 348

    @classmethod
    def title(cls, text, reserved=0):
        heading = label(text, "brand")
        heading.ensurePolished()
        heading.setText(heading.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, cls.CARD_WIDTH - 24 - reserved))
        heading.setToolTip(text)
        return heading

    def __init__(self, cards):
        super().__init__()
        self.cards = cards
        self.columns = 0
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        canvas = QWidget()
        self.grid = QGridLayout(canvas)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.grid.setContentsMargins(0, 0, 0, FEEDBACK_SIZE + FEEDBACK_INSET)
        self.grid.setSpacing(24)
        self.reflow()
        self.setWidget(canvas)

    def reflow(self):
        gap = self.grid.spacing()
        columns = max(1, (self.viewport().width() + gap) // (self.CARD_WIDTH + gap))
        if self.columns == columns:
            return
        self.columns = columns
        for i, card in enumerate(self.cards):
            card.setFixedWidth(self.CARD_WIDTH)
            self.grid.removeWidget(card)
            self.grid.addWidget(card, i // columns, i % columns, Qt.AlignmentFlag.AlignTop)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Safelight")
        self.resize(1260, 860)
        self.setMinimumSize(900, 650)
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(34, 20, 34, 20)
        self.busy = False
        self.imports: list[PendingRoll] = []
        self.discovery = None
        self.auto_review = False
        self.page = None
        self.notice = None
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
        self.review_tips = review_ui.ReviewTips(self)
        self.archive()

    def resizeEvent(self, event):
        self.feedback.move(self.width() - FEEDBACK_SIZE - FEEDBACK_INSET, self.height() - FEEDBACK_SIZE - FEEDBACK_INSET)

    def eventFilter(self, obj, event):
        if (
            event.type() == QEvent.Type.MouseButtonRelease
            and obj is getattr(self, "picture", None)
            and self.mode in ("Review", "Loupe")
            and not self.busy
        ):
            if event.button() == Qt.MouseButton.LeftButton:
                self.toggle_zoom()
                return True
        if event.type() == QEvent.Type.KeyPress and isinstance(obj, QWidget):
            if (
                obj is not self
                and obj.window() is self
                and self.mode in ("Review", "Contact sheet", "Loupe")
                and QApplication.activeModalWidget() is None
                and QApplication.activePopupWidget() is None
            ):
                if self.handle_key(event):
                    return True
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
        if self.busy or self.discovery is not None:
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
            self.message.setVisible(self.mode == "Darkroom")
            self.message.setText(text)
        self.worker = Task(fn)
        self.worker.progress.connect(on_progress or self.message.setText)

        def finish():
            self.busy = False
            self.page.setEnabled(True)
            self.message.clear()
            if self.mode != "Darkroom":
                self.message.hide()
            if self.worker.error:
                (ROOT / "last-error.log").write_text(self.worker.error)
                if on_progress is not None:
                    return done(None)
                QMessageBox.warning(
                    self, "Safelight", self.worker.error.strip().splitlines()[-1] + "\nSee last-error.log in the Safelight data folder."
                )
            else:
                done(self.worker.result)

        self.worker.finished.connect(finish)
        self.worker.start()

    def setup_page(self, mode):
        self.dismiss_notice()
        self.mode = mode
        reviewing = mode in ("Review", "Contact sheet", "Loupe")
        self.setWindowTitle("Safelight" if mode == "Archive" else self.r["title"] + " · Safelight")
        self.outer.setContentsMargins(*((0, 0, 0, 0) if reviewing else (34, 20, 34, 20)))
        self.outer.setSpacing(0 if reviewing else 6)
        self.feedback.setVisible(mode != "Loupe" and not (mode == "Review" and self.zoom))
        if self.page:
            self.page.hide()
            self.page.deleteLater()
        self.page = QWidget()
        self.page.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.outer.addWidget(self.page, 1)
        self.page.setFocus()
        self.feedback.raise_()
        self.message.setVisible(mode == "Darkroom")
        content = QVBoxLayout(self.page)
        if reviewing:
            content.setContentsMargins(0, 0, 0, 0)
            content.setSpacing(0)
            self.content = content
            return
        content.setContentsMargins(0, 0, 0, 0 if mode == "Archive" else FEEDBACK_SIZE + FEEDBACK_INSET)
        content.setSpacing(15)
        brand = label("Safelight", "brand")
        if mode == "Archive":
            self.archive_header = top = QGridLayout()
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
            top.addWidget(button(tr("Print Sheet…"), self.export, "edge"))
        self.content = content

    def archive(self):
        self.setup_page("Archive")
        paths = sorted((ROOT / "rolls").glob("*/roll.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        pending = self.imports
        idle = not pending and self.discovery is None
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.archive_header.addLayout(buttons, 0, 2, Qt.AlignmentFlag.AlignRight)
        sub = templates.labeled_action("", tr("Import Subfolders…"), "")
        sub.setCursor(Qt.CursorShape.PointingHandCursor)
        sub.setEnabled(self.discovery is None)
        sub.setFixedHeight(38)
        bind_safelight_actions({"safelight_subfolders": (sub, self.new_subfolders)})
        buttons.addWidget(sub)
        if not paths and not pending:
            empty = EmptyArchive(self.new)
            empty.setEnabled(self.discovery is None)
            self.content.addWidget(empty, 1)
            return
        add = import_button(self.new)
        add.setFixedHeight(38)
        add.setEnabled(self.discovery is None)
        buttons.addWidget(add)
        try:
            hidden = unloaded_keys(ROOT)
        except (ValueError, OSError):
            hidden = set()
            QMessageBox.warning(self, tr("Roll Archive"), tr("Could not read unloaded.json."))
        loaded = [p for p in paths if p.parent.name not in hidden]
        removed = [p for p in paths if p.parent.name in hidden]
        bar = line(self.content, label(tr("All rolls"), "title"), None)
        if removed:
            restore = review_ui.control(
                "unloaded", partial(self.unloaded_rolls, removed), glyph="archive", caption=tr("Unloaded Rolls") + f" ({len(removed)})"
            )
            restore.setEnabled(idle)
            bar.addWidget(restore)
        if not loaded and not pending:
            self.content.addWidget(label(tr("No rolls loaded"), "brand"))
            self.content.addStretch()
            return
        cards = [self.import_card(item, j == 0) for j, item in enumerate(pending)]
        for path in loaded:
            r = json.loads(path.read_text())
            frames = r["frames"]
            k = sum(x["status"] == "keep" for x in frames)
            u = sum(not x["status"] for x in frames)
            panel = QWidget()
            col = QVBoxLayout(panel)
            b = button("", partial(self.open_roll, r), "tile")
            b.setEnabled(idle)
            first = next((i for i, frame in enumerate(frames) if "error" not in frame), 0)
            b.setIcon(QIcon(pix(proof(r, first, (640, 420)))))
            b.setIconSize(QSize(310, 200))
            col.addWidget(b)
            unload = templates.labeled_action("", tr("Unload…"), "")
            unload.setEnabled(idle)
            bind_safelight_actions({"safelight_unload": (unload, partial(self.unload, r))})
            line(col, ArchiveGrid.title(r["title"], unload.sizeHint().width() + 16), None, unload)
            info = label("   /   ".join(filter(None, (r["film"], r["camera"]))), "mono")
            info.setWordWrap(True)
            col.addWidget(info)
            col.addWidget(label(tr("{total} frames · {kept} keepers · {left} unreviewed", total=len(frames), kept=k, left=u)))
            col.addStretch()
            cards.append(panel)
        self.content.addWidget(ArchiveGrid(cards), 1)

    def unload(self, roll):
        if self.busy:
            return
        cover = next((i for i, frame in enumerate(roll["frames"]) if "error" not in frame), None)
        thumb = pix(proof(roll, cover, (240, 160))) if cover is not None else None
        if review_ui.confirm_unload(self, roll, thumb):
            self.set_visibility(roll["key"], True)

    def unloaded_rolls(self, paths):
        if self.busy or self.discovery is not None:
            return
        self.dismiss_notice()
        entries = []
        try:
            for path in paths:
                if path.is_symlink() or path.parent.is_symlink() or path.parent.parent.is_symlink():
                    raise ValueError(path)
                roll = json.loads(path.read_bytes())
                if roll["key"] != path.parent.name:
                    raise ValueError(path)
                cover = next((i for i, frame in enumerate(roll["frames"]) if "error" not in frame), None)
                try:
                    thumb = pix(proof(roll, cover, (240, 160))) if cover is not None else None
                except OSError:
                    thumb = None
                entries.append((roll, thumb))
            choice = review_ui.unloaded_rolls(self, entries)
            if choice is None:
                return
            index, delete = choice
            key = paths[index].parent.name
            if not delete:
                return self.set_visibility(key, False)
            delete_unloaded(ROOT, key, entries[index][0])
        except (OSError, ValueError, KeyError, TypeError):
            self.archive()
            review_ui.notice(self, tr("Could not update the roll. Check the archive files."), [])
            return
        self.archive()
        show_toast(self, tr("Roll deleted from Safelight"))

    def set_visibility(self, key, unloaded):
        try:
            set_unloaded(ROOT, key, unloaded)
        except (ValueError, OSError):
            QMessageBox.warning(self, tr("Roll Archive"), tr("Could not save unloaded.json."))
            return
        if unloaded and self.r.get("key") == key:
            self.r = {}
        self.archive()
        if unloaded:
            review_ui.notice(self, tr("Roll unloaded"), [(tr("Undo"), partial(self.set_visibility, key, False))])
        else:
            show_toast(self, tr("Roll restored"))

    def import_card(self, item, active):
        meta = item.metadata
        panel = QWidget()
        col = QVBoxLayout(panel)
        cover = label(tr("Checking scans") if active else tr("Queued"))
        cover.setAlignment(CENTER)
        cover.setFixedSize(ArchiveGrid.CARD_WIDTH - 20, 199)
        cover.setStyleSheet(f"background:#292827;color:{SECONDARY};border-radius:8px")
        col.addWidget(cover)
        col.addSpacing(10)
        col.addWidget(ArchiveGrid.title(meta["title"]))
        info = label("   /   ".join(filter(None, (meta["film"], meta["camera"]))), "mono")
        info.setWordWrap(True)
        col.addWidget(info)
        if active:
            self.cover = cover
            self.phase = label(tr("Checking scans"))
            self.count = label("", "mono")
            line(col, self.phase, None, self.count)
            self.meter = QProgressBar()
            self.meter.setTextVisible(False)
            self.meter.setStyleSheet(f"QProgressBar::chunk {{background:{PAPER}}}")
            col.addWidget(self.meter)
            self.draw_progress()
        else:
            col.addWidget(label(tr("{count} frames", count=item.count)))
        col.addStretch()
        return panel

    def proof_progress(self, state):
        self.progress = replace(state, cover=state.cover or self.progress.cover)
        self.draw_progress()

    def draw_progress(self):
        state = self.progress
        if state.done:
            self.phase.setText(tr("Preparing proofs"))
        else:
            self.cover.setText(tr("{count} frames", count=state.total))
        self.count.setText(tr("{done} of {total}", done=state.done, total=state.total))
        self.meter.setRange(0, state.total)
        self.meter.setValue(state.done)
        if state.cover and self.cover.pixmap().isNull():
            image = QPixmap(str(state.cover))
            self.cover.setPixmap(
                image.scaled(self.cover.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )

    def enqueue(self, items):
        waiting = bool(self.imports)
        self.auto_review = not waiting and len(items) == 1
        self.imports.extend(items)
        if waiting:
            self.archive()
        else:
            self.start_import()

    def start_import(self):
        item = self.imports[0]
        self.progress = ProofProgress(0, item.count)
        self.archive()
        self.work("", partial(ingest, item.folder, item.metadata), self.finish_import, on_progress=self.proof_progress)

    def finish_import(self, roll):
        item = self.imports.pop(0)
        if self.imports:
            self.start_import()
        elif roll and self.auto_review and QApplication.activeModalWidget() is None:
            self.open_roll(roll)
        else:
            self.archive()
        if not roll:
            show_toast(self, tr("Could not import “{title}”.", title=item.metadata["title"]))

    def new(self):
        self.auto_review = False
        folder = QFileDialog.getExistingDirectory(self, tr("Import Roll"))
        if folder:
            self.metadata(Path(folder))

    def new_subfolders(self):
        if self.discovery is not None:
            return
        self.auto_review = False
        folder = QFileDialog.getExistingDirectory(self, tr("Import Subfolders as Rolls"))
        if not folder:
            return
        self.search_folder = Path(folder)
        self.discovery = Task(lambda _: scan_subfolders(self.search_folder))
        self.discovery.finished.connect(self.found_folders)
        self.discovery.start()
        self.archive()
        show_toast(self, tr("Checking scans"))

    def found_folders(self):
        task, self.discovery = self.discovery, None
        self.archive()
        if task.error:
            (ROOT / "last-error.log").write_text(task.error)
            return show_toast(self, tr("Could not import “{title}”.", title=self.search_folder.name))
        if not task.result:
            return show_toast(self, tr("No supported scans found."))
        self.metadata(next(iter(task.result)), batch=task.result)

    def metadata(self, path, *, batch=None):
        if path:
            self.auto_review = False
            sources = batch or {path: len(files_at(path))}
            if not any(sources.values()):
                return show_toast(self, tr("No supported scans found."))
            pending = {item.folder.resolve() for item in self.imports}
            batch = {p: count for p, count in sources.items() if p.resolve() not in pending}
            if not batch:
                return show_toast(self, tr("This folder is already in the queue."))
            path = next(iter(batch))
        dialog = RollDialog(self, path, self.r, batch=batch)
        if dialog.exec():
            if path:
                self.enqueue(dialog.pending_rolls())
            else:
                self.r.update(dialog.values())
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
        self.show_marks = True
        self.selecting = False
        self.sheet_position = 0
        self.visible = []
        self.thumbs = {}
        self.zoom = False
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

    def dismiss_notice(self):
        if self.notice is not None:
            self.notice.hide()
            self.notice.deleteLater()
            self.notice = None

    def valid_visible(self):
        return [i for i in self.visible if "error" not in self.rows[i]]

    def thumbnail(self, i):
        f = self.rows[i]
        settings = f["history"][-1]["settings"]
        token = (settings["q"], settings["m"], f["status"] if self.show_marks else "")
        if i not in self.thumbs or self.thumbs[i][0] != token:
            self.thumbs[i] = (token, pix(proof(self.r, i, (650, 432), self.show_marks)))
        return self.thumbs[i][1]

    def review(self):
        todo = self.remaining()
        self.zoom = False
        self.filter = "All"
        self.selected.clear()
        self.selecting = False
        if not todo:
            return self.sheet()
        if self.i not in todo:
            self.i = next((i for i in todo if i > self.i), todo[0])
        self.viewer("Review")

    def viewer(self, mode):
        if mode == "Review" and self.r["cursor"] != self.i:
            self.r["cursor"] = self.i
            self.save()
        self.setup_page(mode)
        self.picture = Photo(pix(proof(self.r, self.i, (1800, 1500))))
        self.picture.setCursor(Qt.CursorShape.PointingHandCursor)
        review_ui.viewer(self, self.picture)

    def toggle_zoom(self):
        if self.mode == "Contact sheet":
            if self.visible:
                self.open_frame(self.i)
        elif self.mode == "Loupe":
            self.sheet()
        elif self.mode == "Review":
            self.zoom = not self.zoom
            self.viewer("Review")

    def sequence(self):
        if self.mode == "Loupe":
            return self.valid_visible()
        if self.mode == "Contact sheet":
            return self.visible
        return [i for i, f in enumerate(self.rows) if "error" not in f]

    def can_browse(self, step):
        seq = self.sequence()
        return len(seq) > 1 and (self.mode == "Review" or 0 <= seq.index(self.i) + step < len(seq))

    def browse(self, step):
        if not self.can_browse(step):
            return
        seq = self.sequence()
        self.i = seq[(seq.index(self.i) + step) % len(seq)]
        self.recent = None
        if self.mode == "Contact sheet":
            self.dismiss_notice()
            self.focus_frame(self.i)
        else:
            self.viewer(self.mode)

    def skip(self):
        todo = [i for i in self.remaining() if i != self.i]
        if not todo:
            return self.sheet()
        self.i = next((i for i in todo if i > self.i), todo[0])
        self.recent = None
        self.viewer("Review")

    def orientation(self, content):
        tools = review_ui.row()
        content.addLayout(tools)
        tools.addStretch()
        review_ui.orient(tools, self)
        tools.addStretch()

    def turn(self, n):
        if self.selecting and not self.selected:
            return
        for i in self.selected if self.mode == "Contact sheet" and self.selected else [self.i]:
            if "error" in self.rows[i]:
                continue
            row = self.rows[i]
            v = dict(row["history"][-1]["settings"])
            if n in (0, 2):
                v.update(q=(n - v["q"]) % 4, m=not v["m"])
            else:
                v.update(q=(v["q"] + n) % 4)
            row["history"].append(version({-1: "Rotate left", 1: "Rotate right", 0: "Flip horizontal", 2: "Flip vertical"}[n], v))
        self.save()
        if self.mode in ("Review", "Loupe"):
            self.viewer(self.mode)
        elif self.mode == "Darkroom":
            self.update_photo()
        else:
            self.sheet()

    def marked_selection(self):
        return [i for i in self.valid_visible() if i in self.selected and self.rows[i]["status"]]

    def set_decision(self, indices, flag):
        changes = [(i, self.rows[i]["status"]) for i in indices]
        self.undo.append((changes, self.filter))
        for i, _ in changes:
            self.rows[i]["status"] = flag
        self.i = changes[0][0]
        self.recent = self.i if flag == "reject" else None
        self.save()

    def clear_marks(self):
        if not self.selecting:
            return
        marked = self.marked_selection()
        if not marked:
            return
        self.set_decision(marked, "")
        self.clear_selection()
        self.focus_frame(self.i)
        message = tr("Cleared 1 mark") if len(marked) == 1 else tr("Cleared {count} marks", count=len(marked))
        review_ui.notice(self, message, [])

    def decide(self, flag, index=None):
        if self.selecting:
            return
        i = self.i if index is None else index
        frame = self.rows[i]
        if "error" in frame or flag not in review_ui.DECISIONS[frame["status"]]:
            return
        previous = frame["status"]
        self.set_decision([i], flag)
        if self.mode == "Review":
            if flag:
                self.review()
            else:
                self.viewer("Review")
        else:
            before = self.sequence()
            after = [j for j in before if self.matches(j)]
            if after and (i not in after or not previous):
                self.i = next((j for j in after if j > i), after[-1])
            if self.mode == "Loupe" and after:
                self.visible = [j for j in self.visible if self.matches(j)]
                self.viewer("Loupe")
            else:
                self.sheet()
                self.focus_frame(self.i)
        if flag == "reject":
            title = tr("Edit Note…") if frame["note"] else tr("Add Note…")
            review_ui.notice(self, tr("Frame {number} rejected", number=f"{i + 1:02}"), [(title, partial(self.note, i))])

    def revert(self):
        if not self.undo or self.selecting:
            return
        changes, self.filter = self.undo.pop()
        for i, status in changes:
            self.rows[i]["status"] = status
        self.i = changes[0][0]
        self.recent = None
        self.save()
        if self.mode == "Review":
            self.viewer("Review")
        elif self.mode == "Loupe":
            self.visible = [i for i in range(len(self.rows)) if self.matches(i)]
            self.viewer("Loupe")
        else:
            self.sheet()
            self.focus_frame(self.i)

    def note(self, i):
        if i is None or self.rows[i]["status"] != "reject":
            return
        self.dismiss_notice()
        value = review_ui.rejection_note(self, i)
        if value is None:
            return
        self.rows[i]["note"] = value
        self.save()
        if self.mode == "Contact sheet":
            self.sheet()
        else:
            self.viewer(self.mode)
        show_toast(self, tr("Saved note") if value else tr("Cleared note"))

    def matches(self, i):
        flag = review_ui.FILTERS[self.filter]
        return flag is None or self.rows[i]["status"] == flag

    def sheet(self, *, reset=False):
        if self.mode == "Contact sheet" and self.visible:
            self.sheet_position = self.sheet_area.verticalScrollBar().value()
        if reset:
            self.sheet_position = 0
        self.zoom = False
        self.setup_page("Contact sheet")
        self.visible = [i for i in range(len(self.rows)) if self.matches(i)]
        if self.visible and self.i not in self.visible:
            self.i = self.visible[0]
        self.selected.intersection_update(self.valid_visible())
        if not self.valid_visible():
            self.selecting = False
        review_ui.sheet(self)
        if self.visible:
            self.sheet_area.verticalScrollBar().setValue(self.sheet_position)
            area = self.sheet_area
            QTimer.singleShot(
                0,
                lambda: area.verticalScrollBar().setValue(self.sheet_position)
                if self.mode == "Contact sheet" and self.visible and area is self.sheet_area
                else None,
            )

    def filter_by(self, title):
        self.filter = title
        self.selected.clear()
        self.selecting = False
        self.recent = None
        self.sheet(reset=True)

    def begin_selection(self):
        self.selecting = True
        self.sheet()

    def toggle_marks(self):
        self.show_marks = not self.show_marks
        self.sheet()

    def toggle(self, i, on):
        self.selecting = True
        if on:
            self.selected.add(i)
        else:
            self.selected.discard(i)
        self.i = i
        self.sheet()

    def open_frame(self, i):
        if "error" in self.rows[i]:
            return
        if self.selecting or QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier:
            return self.toggle(i, i not in self.selected)
        self.sheet_position = self.sheet_area.verticalScrollBar().value()
        self.recent = None
        self.i = i
        self.viewer("Loupe")

    def focus_frame(self, i):
        if i in self.visible:
            tile = self.sheet_area.tiles[i]
            tile.photo.setFocus()
            self.sheet_area.ensureWidgetVisible(tile, 0, 8)
            self.sheet_position = self.sheet_area.verticalScrollBar().value()

    def select_all(self):
        self.selecting = True
        self.selected = set(self.valid_visible())
        self.sheet()

    def deselect(self):
        self.selected.clear()
        self.sheet()

    def clear_selection(self):
        self.selecting = False
        self.deselect()

    def retry(self, i):
        def done(data):
            atomic(ROOT / "rolls" / self.r["key"] / f"{i}.jpg", data)
            self.rows[i]["proof_sha256"] = hashlib.sha256(data).hexdigest()
            self.rows[i].pop("error", None)
            self.save()
            self.sheet()

        self.work("Retrying…", lambda _: develop(self.rows[i], BASE, 1600), done)

    def edit(self, i, queue=None):
        self.i = i
        self.selecting = False
        self.selected.clear()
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
        self.picture.setStyleSheet("background:#ffffff;padding:22px")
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
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("Save"),
            str(Path.home() / "Pictures" / name),
            f"{ext.upper()} (*.{ext})",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() != "." + ext:
            p = Path(str(p) + "." + ext)
        if p.exists():
            review_ui.file_conflict(self, p.name)
            return
        destination = str(p.resolve()).casefold()
        private = str((ROOT / "rolls").resolve()).casefold() + os.sep
        if destination.startswith(private) or any(destination == str(Path(f["asset"]["path"]).resolve()).casefold() for f in self.rows):
            QMessageBox.warning(self, tr("Save"), tr("Save a new file outside the Safelight archive."))
            return
        self.work(
            tr("Saving {name}", name=p.name),
            lambda _: atomic(p, fn()),
            lambda _: show_toast(self, tr("Saved {name}", name=p.name)),
        )

    def jpeg(self):
        self.output(f"Safelight-{self.i + 1:02}.jpg", "jpg", lambda: develop(self.row, self.settings, 0))

    def export(self):
        from safelight_print_ui import PrintDialog

        if not self.busy:
            directory = ROOT / "rolls" / self.r["key"]
            frames = [f if (directory / f"{i}.jpg").is_file() else dict(f, error="missing") for i, f in enumerate(self.rows)]
            PrintDialog(self, dict(self.r, frames=frames), proof).exec()

    def keyPressEvent(self, e):
        if not self.handle_key(e):
            super().keyPressEvent(e)

    def handle_key(self, e):
        if self.busy or self.mode == "Archive":
            return False
        action = safelight_shortcut(e)
        if not action:
            return False
        if action == "feedback":
            self.report()
            return True
        if self.mode == "Darkroom":
            if action == "loupe":
                self.baseline()
            elif action in review_ui.ORIENTATION:
                self.turn(review_ui.ORIENTATION[action])
            else:
                return False
            return True
        grid = self.mode == "Contact sheet"
        if action == "escape":
            if self.selecting:
                self.clear_selection()
            elif self.zoom:
                self.toggle_zoom()
            elif not grid:
                self.sheet()
            else:
                self.dismiss_notice()
        elif action == "keys":
            review_ui.shortcuts(self)
        elif action == "undo":
            self.revert()
        elif action == "note" and not self.selecting:
            self.note(self.recent if self.recent is not None else self.i)
        elif grid and not self.visible:
            return False
        elif action == "all" and grid and self.valid_visible():
            self.select_all()
        elif action in ("prev", "next"):
            self.browse(1 if action == "next" else -1)
        elif grid and action in ("up", "down"):
            self.browse(self.sheet_area.columns * (1 if action == "down" else -1))
        elif action == "loupe":
            focus = QApplication.focusWidget()
            if isinstance(focus, QPushButton) and focus.objectName() != "loupe":
                return False
            self.toggle_zoom()
        elif action in ("keep", "reject"):
            self.decide(action)
        elif action in review_ui.ORIENTATION:
            self.turn(review_ui.ORIENTATION[action])
        else:
            return False
        return True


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
