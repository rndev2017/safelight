"""Safelight desktop beta. All processing is in-process through NegPy."""
# ruff: noqa: E402 -- isolate NegPy storage before its first import

import os
import sys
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
    QDialog,
    QComboBox,
    QSlider,
    QProgressBar,
    QSizePolicy,
)
from PIL import Image, ImageOps
from safelight_engine import prepare, render
from safelight_feedback import FeedbackDialog, FeedbackHistory, load_reports, show_toast
from safelight_app.review import ReviewSession
from safelight_app.roll import FrameData, RollData, with_frame_updates
from safelight_app.storage import RollStore, RollStoreError, atomic
from safelight_archive import PendingRoll, ProofProgress, files_at, scan_subfolders
from safelight_import import RollDialog
import safelight_review as review_ui
from negpy.desktop.view.styles import templates
from safelight_view import SafelightAlert as QMessageBox, SafelightDialog
from safelight_view import ART, FEEDBACK_INSET, FEEDBACK_SIZE, PAPER, RULE, SECONDARY, EmptyArchive, feedback_button, import_button
from negpy.desktop.view.keyboard_shortcuts import bind_safelight_actions, safelight_shortcut
from negpy.desktop.view.shortcut_registry import REGISTRY, SAFELIGHT_ACTIONS
from negpy.kernel.system.i18n import tr
from negpy.domain.models import WorkspaceConfig
from negpy.services.export.contact_sheet_roll import SheetFrame
from negpy.features.exposure.papers import profiles_for_mode
from negpy.kernel.image.logic import calculate_file_hash

STORE = RollStore(ROOT)
HERE = Path(__file__).resolve().parent
CENTER = Qt.AlignmentFlag.AlignCenter
BASE = dict(values=[0] * 5, q=0, m=False, paper="neutral", sharp=25, vignette=0, glow=0)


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
    key = STORE.create()
    project: RollData = dict(**meta, folder=str(folder), key=key, frames=[], cursor=0)
    completed = 0
    for i, f in enumerate(frames):
        row = FrameData(asset=f.asset, config=f.config.to_dict(), status="", note="", history=[version("Original proof", BASE)])
        try:
            row["proof_sha256"] = STORE.write_proof(key, i, render(f))
        except Exception as ex:
            row["error"] = str(ex)
        else:
            completed += 1
            progress(ProofProgress(completed, len(frames), STORE.proof_path(key, i) if completed == 1 else None))
        project["frames"].append(row)
    if all("error" in f for f in project["frames"]):
        raise RuntimeError(project["frames"][0]["error"])
    STORE.save(project)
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
    path = STORE.proof_path(r["key"], i)
    try:
        with Image.open(path) as source:
            im = source.convert("RGB")
    except FileNotFoundError:
        return Image.new("RGB", size, "#493b38")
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
        self._session: ReviewSession | None = None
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
        archive = STORE.list_rolls()
        if archive.index_error:
            QMessageBox.warning(
                self, tr("Roll Archive"), tr("Could not read unloaded.json. Check the file before you unload, restore or delete a roll.")
            )
        if archive.failures:
            QMessageBox.warning(
                self, tr("Roll Archive"), tr("Could not read one or more rolls. Check the archive files. You can open the other rolls.")
            )
        pending = self.imports
        idle = not pending and self.discovery is None
        sub = templates.labeled_action("", tr("Import Subfolders…"), "")
        sub.setCursor(Qt.CursorShape.PointingHandCursor)
        sub.setEnabled(self.discovery is None)
        bind_safelight_actions({"safelight_subfolders": (sub, self.new_subfolders)})
        if not archive.loaded and not archive.unloaded and not pending and not archive.failures:
            empty = EmptyArchive(self.new, sub)
            empty.setEnabled(self.discovery is None)
            self.content.addWidget(empty, 1)
            return
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.archive_header.addLayout(buttons, 0, 2, Qt.AlignmentFlag.AlignRight)
        sub.setFixedHeight(38)
        buttons.addWidget(sub)
        add = import_button(self.new)
        add.setFixedHeight(38)
        add.setEnabled(self.discovery is None)
        buttons.addWidget(add)
        bar = line(self.content, label(tr("All rolls"), "title"), None)
        if archive.unloaded:
            restore = review_ui.control(
                "unloaded",
                partial(self.unloaded_rolls, archive.unloaded),
                glyph="archive",
                caption=tr("Unloaded Rolls") + f" ({len(archive.unloaded)})",
            )
            restore.setEnabled(idle)
            bar.addWidget(restore)
        if not archive.loaded and not pending:
            self.content.addWidget(label(tr("No rolls loaded"), "brand"))
            self.content.addStretch()
            return
        cards = [self.import_card(item, j == 0) for j, item in enumerate(pending)]
        for r in archive.loaded:
            frames = r["frames"]
            k = sum(x["status"] == "keep" for x in frames)
            u = sum(not x["status"] for x in frames)
            panel = QWidget()
            col = QVBoxLayout(panel)
            b = button("", partial(self.open_roll, r), "tile")
            b.setEnabled(idle)
            cover = self.roll_thumbnail(r, (640, 420))
            if cover is not None:
                b.setIcon(QIcon(cover))
            b.setIconSize(QSize(310, 200))
            col.addWidget(b)
            unload = templates.labeled_action("", tr("Unload…"), "")
            unload.setEnabled(idle and archive.index_error is None)
            bind_safelight_actions({"safelight_unload": (unload, partial(self.unload, r))})
            line(col, ArchiveGrid.title(r["title"], unload.sizeHint().width() + 16), None, unload)
            info = label("   /   ".join(filter(None, (r["film"], r["camera"]))), "mono")
            info.setWordWrap(True)
            col.addWidget(info)
            col.addWidget(label(tr("{total} frames · {kept} keepers · {left} unreviewed", total=len(frames), kept=k, left=u)))
            col.addStretch()
            cards.append(panel)
        self.content.addWidget(ArchiveGrid(cards), 1)

    def roll_thumbnail(self, roll, size=(240, 160)):
        cover = next((i for i, frame in enumerate(roll["frames"]) if "error" not in frame), None)
        try:
            return pix(proof(roll, cover, size)) if cover is not None else None
        except OSError:
            return None

    def unload(self, roll):
        if self.busy:
            return
        if review_ui.confirm_unload(self, roll, self.roll_thumbnail(roll)):
            self.set_visibility(roll["key"], True)

    def unloaded_rolls(self, rolls):
        if self.busy or self.discovery is not None:
            return
        self.dismiss_notice()
        entries = [(roll, self.roll_thumbnail(roll)) for roll in rolls]
        try:
            choice = review_ui.unloaded_rolls(self, entries)
            if choice is None:
                return
            index, delete = choice
            roll = rolls[index]
            if not delete:
                return self.set_visibility(roll["key"], False)
            STORE.delete_unloaded(roll)
        except RollStoreError:
            self.archive()
            review_ui.notice(self, tr("Could not update the roll. Check the archive files."), [])
            return
        self.archive()
        show_toast(self, tr("Roll deleted from Safelight"))

    def set_visibility(self, key, unloaded):
        try:
            STORE.set_unloaded(key, unloaded)
        except RollStoreError:
            QMessageBox.warning(self, tr("Roll Archive"), tr("Could not save unloaded.json."))
            return
        if unloaded and self.r.get("key") == key:
            self._session = None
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
                candidate = self.r.copy()
                candidate.update(dialog.values())
                if self._run_review(self.session.replace_roll, candidate):
                    self.sheet()
        dialog.deleteLater()

    def save(self, candidate=None):
        STORE.save(self.r if candidate is None else candidate)

    def _run_review(self, command, *args):
        try:
            return command(*args)
        except OSError:
            QMessageBox.warning(self, tr("Review"), tr("Could not save the review. Check the available disk space and try again."))
            return False

    def open_roll(self, r: RollData):
        session = self._run_review(ReviewSession, r, lambda candidate: self.save(candidate))
        if not session:
            return
        self._session = session
        self.show_marks = True
        self.sheet_position = 0
        self.sheet_area = None
        self.thumbs = {}
        self.zoom = False
        self._show_review()

    @property
    def session(self) -> ReviewSession:
        if self._session is None:
            raise RuntimeError("No roll is open")
        return self._session

    @property
    def r(self):
        return self._session.roll if self._session is not None else {}

    @property
    def i(self):
        return self.edit_index if self.mode == "Darkroom" else self.session.state.index

    @property
    def recent(self):
        return self.session.state.recent

    @property
    def undo(self):
        return self.session.state.undo

    @property
    def selecting(self):
        return self.session.state.selecting

    @property
    def selected(self):
        return self.session.state.selected

    @property
    def filter(self):
        return self.session.state.filter

    @property
    def visible(self):
        return self.session.visible()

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
        return self.session.pending()

    def dismiss_notice(self):
        if self.notice is not None:
            self.notice.hide()
            self.notice.deleteLater()
            self.notice = None

    def valid_visible(self):
        return self.session.selectable()

    def thumbnail(self, i):
        f = self.rows[i]
        settings = f["history"][-1]["settings"]
        token = (settings["q"], settings["m"], f["status"] if self.show_marks else "")
        if i not in self.thumbs or self.thumbs[i][0] != token:
            self.thumbs[i] = (token, pix(proof(self.r, i, (650, 432), self.show_marks)))
        return self.thumbs[i][1]

    def review(self):
        if self._run_review(self.session.resume):
            self.zoom = False
            self._show_review()

    def _show_review(self, *, focus=False):
        state = self.session.state
        if state.surface == "Contact sheet":
            self._draw_sheet()
            if focus:
                self.focus_frame(state.index)
            return
        self.setup_page(state.surface)
        self.picture = Photo(pix(proof(self.r, state.index, (1800, 1500))))
        self.picture.setCursor(Qt.CursorShape.PointingHandCursor)
        review_ui.viewer(self, self.picture)

    def toggle_zoom(self):
        state = self.session.state
        if state.surface == "Contact sheet":
            self.open_frame(state.index)
        elif state.surface == "Loupe":
            self.sheet()
        else:
            self.zoom = not self.zoom
            self._show_review()

    def sequence(self):
        return self.session.sequence()

    def browse(self, step):
        if not self._run_review(self.session.browse, step):
            return
        if self.session.state.surface == "Contact sheet":
            self.dismiss_notice()
            self.focus_frame(self.session.state.index)
        else:
            self._show_review()

    def skip(self):
        if self._run_review(self.session.skip):
            self._show_review()

    def orientation(self, content):
        tools = review_ui.row()
        content.addLayout(tools)
        tools.addStretch()
        review_ui.orient(tools, self)
        tools.addStretch()

    def turn(self, n):
        targets = [self.edit_index] if self.mode == "Darkroom" else self.session.orientation_targets()
        versions = {}
        for i in targets:
            row = self.rows[i]
            v = dict(row["history"][-1]["settings"])
            if n in (0, 2):
                v.update(q=(n - v["q"]) % 4, m=not v["m"])
            else:
                v.update(q=(v["q"] + n) % 4)
            versions[i] = version({-1: "Rotate left", 1: "Rotate right", 0: "Flip horizontal", 2: "Flip vertical"}[n], v)
        if not self._add_versions(versions):
            return
        if self.mode == "Darkroom":
            self.update_photo()
        else:
            self._show_review()

    def _add_versions(self, versions):
        if not versions:
            return False
        candidate = with_frame_updates(self.r, {i: self.rows[i] for i in versions})
        for i, entry in versions.items():
            candidate["frames"][i]["history"].append(entry)
        return self._run_review(self.session.replace_roll, candidate)

    def clear_marks(self):
        count = len(self.session.marked_selection())
        if not self._run_review(self.session.clear_marks):
            return
        self._show_review(focus=True)
        message = tr("Cleared 1 mark") if count == 1 else tr("Cleared {count} marks", count=count)
        review_ui.notice(self, message, [])

    def decide(self, flag, index=None):
        if not self._run_review(self.session.decide, flag, index):
            return
        if self.session.state.surface == "Review" and flag:
            self.zoom = False
        self._show_review(focus=True)
        i = self.session.state.recent
        if i is not None:
            title = tr("Edit Note…") if self.rows[i]["note"] else tr("Add Note…")
            review_ui.notice(self, tr("Frame {number} rejected", number=f"{i + 1:02}"), [(title, partial(self.note, i))])

    def revert(self):
        if self._run_review(self.session.undo):
            self._show_review(focus=True)

    def note(self, index=None):
        i = self.session.note_target(index)
        if i is None:
            return
        value = review_ui.rejection_note(self, i)
        if value is None or not self._run_review(self.session.set_note, i, value):
            return
        self._show_review()
        show_toast(self, tr("Saved note") if value else tr("Cleared note"))

    def sheet(self):
        self.session.show_sheet(self.edit_index if self.mode == "Darkroom" else None)
        self._draw_sheet()

    def _draw_sheet(self, *, reset=False):
        if self.mode == "Contact sheet" and self.sheet_area is not None:
            self.sheet_position = self.sheet_area.verticalScrollBar().value()
        if reset:
            self.sheet_position = 0
        self.zoom = False
        self.sheet_area = None
        self.setup_page("Contact sheet")
        review_ui.sheet(self)
        if self.sheet_area is not None:
            area = self.sheet_area
            area.verticalScrollBar().setValue(self.sheet_position)
            QTimer.singleShot(
                0,
                lambda: area.verticalScrollBar().setValue(self.sheet_position)
                if self.mode == "Contact sheet" and area is self.sheet_area
                else None,
            )

    def filter_by(self, title):
        self.session.filter_by(title)
        self._draw_sheet(reset=True)

    def begin_selection(self):
        if self.session.begin_selection():
            self._draw_sheet()

    def toggle_marks(self):
        self.show_marks = not self.show_marks
        self._draw_sheet()

    def toggle(self, i, on):
        if self.session.toggle(i, on):
            self._draw_sheet()

    def open_frame(self, i):
        if self.mode != "Contact sheet" or self.sheet_area is None:
            return
        extend = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
        if not self.session.activate_frame(i, extend_selection=extend):
            return
        if self.session.state.surface == "Loupe":
            self.sheet_position = self.sheet_area.verticalScrollBar().value()
        self._show_review()

    def tile_focused(self, i):
        if self.mode == "Contact sheet" and self.session.focus_frame(i):
            self.dismiss_notice()

    def focus_frame(self, i):
        if self.sheet_area is not None and i in self.sheet_area.tiles:
            tile = self.sheet_area.tiles[i]
            tile.photo.setFocus()
            self.sheet_area.ensureWidgetVisible(tile, 0, 8)
            self.sheet_position = self.sheet_area.verticalScrollBar().value()

    def select_all(self):
        if self.session.select_all():
            self._draw_sheet()

    def deselect(self):
        self.session.deselect()
        self._draw_sheet()

    def clear_selection(self):
        self.session.clear_selection()
        self._draw_sheet()

    def retry(self, i):
        def done(data):
            try:
                candidate = STORE.prepare_retry(self.r, i, data)
                self.session.replace_roll(candidate)
            except OSError:
                message = tr(
                    "Could not save the proof for {name}. Check the available disk space and try again.", name=self.rows[i]["asset"]["name"]
                )
                QMessageBox.warning(self, self.r["title"], message)
                return
            self.sheet()

        self.work("Retrying…", lambda _: develop(self.rows[i], BASE, 1600), done)

    def edit(self, i, queue=None):
        self.edit_index = i
        self.session.clear_selection()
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
        if self._add_versions({self.i: version(name, v)}):
            self.update_photo()
        else:
            self.edit(self.i, self.queue)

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
            d = SafelightDialog(self, name)
            content = d.body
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
            d.deleteLater()
            if ix < 0:
                return
            v = choices[ix][1]
            if name == "Pick better" and step + 1 < rounds:
                self.options(name, v, step + 1)
            elif v != self.settings and self._add_versions({self.i: version(name, v)}):
                self.edit(self.i, self.queue)

        self.work("Preparing comparisons…", collect, pick)

    def screenSize(self):
        return QApplication.primaryScreen().availableGeometry().size()

    def history(self):
        hist = self.row["history"]
        d = SafelightDialog(self, tr("Compare Prints"))
        d.resize(920, 570)
        content = d.body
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
            if not self._add_versions({self.i: version(f"Restored V{index}", hist[index]["settings"])}):
                return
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
        d.deleteLater()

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
        private = str(STORE.directory.resolve()).casefold() + os.sep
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
            frames = [f if STORE.proof_path(self.r["key"], i).is_file() else dict(f, error="missing") for i, f in enumerate(self.rows)]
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
        state = self.session.state
        grid = state.surface == "Contact sheet"
        if action == "escape":
            if state.selecting:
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
        elif action == "note" and not state.selecting:
            self.note()
        elif grid and self.sheet_area is None:
            return False
        elif action == "all" and grid and self.session.selectable():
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
