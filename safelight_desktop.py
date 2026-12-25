"""Safelight desktop beta. All processing is in-process through NegPy."""
# ruff: noqa: E402 -- isolate NegPy storage before its first import

import os
import json
import sys
import safelight_marks
import traceback
from collections import OrderedDict
from pathlib import Path
from functools import partial
from threading import Lock

ROOT = Path(os.environ.get("SAFELIGHT_HOME", Path.home() / "Library" / "Application Support" / "Safelight"))
ROOT.mkdir(parents=True, exist_ok=True)
os.environ["NEGPY_USER_DIR"] = str(ROOT / "engine")
from PyQt6.QtCore import QDateTime, QLocale, QEvent, Qt, QThread, pyqtSignal, QTimer, QLockFile
from PyQt6.QtGui import QPixmap, QIcon, QFontDatabase, QImage, QKeySequence, QKeyEvent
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
    QWIDGETSIZE_MAX,
    QSizePolicy,
)
from PIL import Image
from safelight_engine import (
    ProofPreviews,
    develop,
    needs_previews,
    original_config,
    original_proof,
    prepare,
    render,
    render_proofs,
    snapshot,
)
from safelight_app.live_render import LiveRenderer
from safelight_app.live_preview import encode_preview
from safelight_app.controls import FOCUS, IMPORT_ERROR, RollTitle, control, description
from safelight_app.files import file_revision
from safelight_app.archive_card import cover_widget, roll_caption
from safelight_app.edits import EditDraft, StaleEdit, prepare_edits, version
from safelight_app.orientation import OrientationAction
from safelight_app.previews import PreviewQueue, preview_key
from safelight_app.print_settings import PrintSettings, saved_orientation
from safelight_feedback import FeedbackDialog, FeedbackHistory, load_reports, show_toast
from safelight_app.review import ReviewSession
from safelight_app.roll import FrameData, RollData, latest_settings, with_frame_updates
from safelight_app.storage import RollStore, RollStoreError, atomic
from safelight_app.imports import ImportQueue
from safelight_app.import_status import (
    ImportStatus,
    ProofStatus,
    proof_meter,
    failed_count,
    proof_summary,
    failure_cover,
    failure_hint,
    import_phase,
    finishing_count,
)
from safelight_app.controls import version_selector
from negpy.desktop.view.widgets.elided_label import ElidedLabel
from safelight_archive import ProofProgress, files_at, scan_subfolders
from safelight_import import RollDialog
import safelight_review as review_ui
from negpy.desktop.view.styles import templates
from safelight_view import SafelightAlert as QMessageBox, SafelightDialog
from safelight_view import ART, FEEDBACK_INSET, FEEDBACK_SIZE, PAPER, RULE, SECONDARY, EmptyArchive, feedback_button, import_button
from negpy.desktop.view.keyboard_shortcuts import bind_safelight_actions, safelight_shortcut
from negpy.desktop.view.shortcut_registry import REGISTRY, SAFELIGHT_ACTIONS
from negpy.kernel.system.i18n import language, tr
from safelight_app.darkroom.editor import Editor
from safelight_app.darkroom.enlarger import Position

STORE = RollStore(ROOT)
HERE = Path(__file__).resolve().parent
APP_NAME = "Safelight"
CENTER = Qt.AlignmentFlag.AlignCenter
BASE = PrintSettings().to_dict()


def ingest(folder, meta, progress):
    paths = files_at(folder)
    if not paths:
        raise ValueError(tr("No supported scans found."))
    progress(ProofProgress(0, len(paths)))
    if not needs_previews(paths):
        return _store_import(folder, meta, progress, prepare(paths, meta["bw"], meta["crop"]))
    previews = ProofPreviews(len(paths))
    frames = prepare(paths, meta["bw"], meta["crop"], previews=previews)
    renderer = LiveRenderer(previews)
    try:
        return _store_import(folder, meta, progress, frames, renderer)
    finally:
        renderer.close()


def _store_import(folder, meta, progress, frames, renderer=None):
    key = STORE.create()
    project: RollData = dict(**meta, folder=str(folder), key=key, frames=[], cursor=0)
    for f in frames:
        project["frames"].append(
            FrameData(
                asset=f.asset,
                config=f.config.to_dict(),
                status="",
                note="",
                history=[version(tr("Original proof"), PrintSettings().to_dict())],
            )
        )
    failed = done = 0
    write_error = None
    has_cover = False
    previews = renderer is not None
    lock = Lock()

    def publish(i, data=None, error=None):
        nonlocal done, failed, has_cover, write_error
        # NegPy can finish JPEGs out of order. Serialize publication and progress together.
        with lock:
            row = project["frames"][i]
            cover = None
            if error is None:
                try:
                    if previews:
                        row["preview_sha256"] = STORE.write_proof(key, i, data, preview=True)
                    else:
                        row["proof_sha256"] = STORE.write_proof(key, i, data)
                except Exception as exc:
                    error = exc
            if error is not None:
                if isinstance(error, RollStoreError):
                    write_error = error
                row["error"] = str(error)
                failed += 1
            elif not has_cover:
                cover = STORE.preview_path(key, i) if previews else STORE.proof_path(key, i)
                has_cover = True
            done += 1
            progress(ProofProgress(done, len(frames), cover, failed, previews=previews))

    if not previews:
        render_proofs(frames, publish)
    for i, frame in enumerate(frames):
        row = project["frames"][i]
        if "proof_sha256" in row or "error" in row:
            continue
        try:
            if renderer is not None:
                saved = snapshot(BASE, original_config(frame.config))
                data = encode_preview(renderer.render(row, saved))
            else:
                data = render(frame)
        except Exception as exc:
            publish(i, error=exc)
        else:
            publish(i, data)
    if not has_cover:
        if write_error:
            raise write_error
        raise RuntimeError(project["frames"][0]["error"])
    STORE.save(project)
    return project


def proof(r, i, size, mark=False):
    row = r["frames"][i]
    saved = latest_settings(row)
    try:
        path = STORE.frame_proof_path(r["key"], i, saved, preview="preview_sha256" in row)
        im = proof_image(path, saved_orientation(saved), size)
    except OSError:
        im = Image.new("RGB", size, "#493b38")
    if mark and row["status"]:
        ink = safelight_marks.pencil(im.size, row["status"], i)
        im.paste(ink, mask=ink)
    return im


def proof_image(path, orientation, size):
    try:
        with Image.open(path) as source:
            im = source.convert("RGB")
    except FileNotFoundError:
        return Image.new("RGB", size, "#493b38")
    im = orientation.apply_to_proof(im)
    im.thumbnail(size)
    return im


def pdf(r, indices, marks):
    from safelight_print import ContactPrint

    return ContactPrint(r, proof, indices=indices, marks=marks).pdf()


class ImportFailure(Exception):
    pass


def background_retry(frame, _progress):
    import negpy_core

    negpy_core.set_background_thread(True)
    try:
        return original_proof(frame) if "preview_sha256" in frame else develop(frame, BASE, 1600)
    finally:
        negpy_core.set_background_thread(False)


def background_import(item, progress):
    import negpy_core

    negpy_core.set_background_thread(True)
    try:
        return ingest(item.folder, item.metadata, progress)
    except RollStoreError as error:
        raise ImportFailure("storage") from error
    except Exception as error:
        raise ImportFailure("scans" if item.folder.is_dir() else "folder") from error
    finally:
        negpy_core.set_background_thread(False)


class Task(QThread):
    progress = pyqtSignal(object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.error = None

    def run(self):
        try:
            self.result = self.fn(self.progress.emit)
        except Exception as error:
            self.error = traceback.format_exc()
            self.reason = str(error) if isinstance(error, ImportFailure) else "scans"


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


def edit_time(entry, current):
    stamp = QDateTime.fromString(str(entry.get("time", "")), Qt.DateFormat.ISODate)
    parts = []
    if stamp.isValid():
        local = stamp.toLocalTime()
        locale = QLocale(language())
        date_format = "MMM d, yyyy" if language() == "en" else locale.dateFormat(QLocale.FormatType.ShortFormat)
        parts.append(locale.toString(local.date(), date_format))
        parts.append(locale.toString(local.time(), QLocale.FormatType.ShortFormat))
    if current:
        parts.append(tr("Current"))
    return " · ".join(parts)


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

    def show_message(self, message):
        self.original = None
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setText(message)

    def resizeEvent(self, event):
        if self.original is not None:
            self.show_photo(self.original)


class ArchiveGrid(QScrollArea):
    CARD_WIDTH = 360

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
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.grid.setContentsMargins(0, 0, 0, FEEDBACK_SIZE + FEEDBACK_INSET)
        self.grid.setSpacing(24)
        self.setStyleSheet(review_ui.SCROLL_STYLE)
        self.reflow()
        self.setWidget(canvas)

    def reflow(self):
        gap = self.grid.spacing()
        columns = min(2, max(1, (self.viewport().width() + gap) // (self.CARD_WIDTH + gap)))
        if self.columns == columns:
            return
        self.columns = columns
        self.grid.setColumnMinimumWidth(1, self.CARD_WIDTH if columns == 2 else 0)
        for i, card in enumerate(self.cards):
            card.setFixedWidth(self.CARD_WIDTH)
            self.grid.removeWidget(card)
            self.grid.addWidget(card, i // columns, i % columns, Qt.AlignmentFlag.AlignTop)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()


class Window(QWidget):
    original_finished = pyqtSignal(str, int)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1260, 860)
        self.setMinimumSize(900, 650)
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(34, 20, 34, 20)
        self.busy = False
        self.covers = OrderedDict()
        self.imports = ImportQueue()
        self.failure_file = ROOT / "failed-imports.json"
        try:
            self.imports.load_failures(self.failure_file)
        except (OSError, ValueError, RecursionError):
            traceback.print_exc()
        self.retries = {}
        self.retry_errors = {}
        self.retry_worker = None
        self._close_after_proof = False
        self.proof_status = None
        self._finishing_key = None
        self.import_worker = None
        self.import_status = None
        self.discovery = None
        self.page = None
        self.editor = None
        self.tools_position = Position()
        self.notice = None
        self._session: ReviewSession | None = None
        self._workspace = "Archive"
        self.sheet_area = None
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
        if event.type() == QEvent.Type.MouseButtonPress and self.editor and obj is not self.editor.desk.scale:
            self.editor.desk.scale.commit_click()
        if (
            event.type() == QEvent.Type.MouseButtonRelease
            and obj is getattr(self, "picture", None)
            and self.mode in ("Review", "Loupe")
            and not self.busy
        ):
            if event.button() == Qt.MouseButton.LeftButton:
                self.toggle_zoom()
                return True
        if (
            event.type() == QEvent.Type.KeyRelease
            and self.editor
            and self.editor.table
            and safelight_shortcut(event) == "loupe"
            and self.editor.table.holding
        ):
            self.editor.table.hold(False)
            return True
        if event.type() == QEvent.Type.KeyPress and isinstance(obj, QWidget):
            if isinstance(obj, QPushButton) and obj.objectName() in ("import_progress", "retry") and event.key() == Qt.Key.Key_Space:
                return False
            if isinstance(obj, RollTitle) and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                return False
            if (
                isinstance(obj, QPushButton)
                and (obj.window() is self or obj.window().parentWidget() is self)
                and obj.objectName()
                in (
                    "tile",
                    "unload",
                    "failed_scans",
                    "retry",
                    "retry_import",
                    "historyChoice",
                    "restoreVersion",
                    "import_progress",
                    "open_import",
                )
                and obj.hasFocus()
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            ):
                if not event.isAutoRepeat():
                    obj.click()
                return True
            if (
                obj is not self
                and obj.window() is self
                and self.mode in ("Review", "Contact sheet", "Loupe", "Darkroom")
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
        frame = None
        if self.mode == "Darkroom":
            frame = self.edit_index + 1
        elif self.mode != "Archive":
            frame = self.session.state.index + 1
        dialog = FeedbackDialog(target, shot, ROOT, self.mode, frame, repo=None)
        if dialog.exec():
            show_toast(target, tr("Saved feedback"))
            if isinstance(target, FeedbackHistory):
                target.refresh()
        dialog.deleteLater()

    def closeEvent(self, e):
        if self.busy or self.retries or self.import_worker is not None or self.discovery is not None:
            if (
                self.can_open_import()
                and self.import_worker is None
                and self.retries
                and all("preview_sha256" in row for row in self.retries.values())
            ):
                self._close_after_proof = True
                self.setEnabled(False)
            show_toast(self, tr("Wait for processing to finish."))
            e.ignore()
        else:
            if self.editor:
                self.editor.close_previews()
            e.accept()

    def work(self, text, fn, done):
        if self.busy:
            return
        self.busy = True
        self.page.setEnabled(False)
        self.message.setVisible(self.mode == "Darkroom")
        self.message.setText(text)
        self.worker = Task(fn)
        self.worker.progress.connect(self.message.setText)

        def finish():
            self.busy = False
            self.page.setEnabled(True)
            self.message.clear()
            self.message.hide()
            if self.worker.error:
                (ROOT / "last-error.log").write_text(self.worker.error)
                QMessageBox.warning(
                    self, APP_NAME, self.worker.error.strip().splitlines()[-1] + "\nSee last-error.log in the Safelight data folder."
                )
            else:
                done(self.worker.result)

        self.worker.finished.connect(finish)
        self.worker.start()

    @property
    def mode(self):
        return self.session.state.surface if self._workspace == "Review" else self._workspace

    def setup_page(self, workspace):
        if self.editor:
            self.editor.close_previews()
            self.editor = None
        self.dismiss_notice()
        self.sheet_area = None
        self.import_status = None
        self.proof_status = None
        self.proof_captions = {}
        self._workspace = workspace
        mode = self.mode
        full_bleed = workspace in ("Review", "Darkroom")
        self.setWindowTitle(APP_NAME if mode == "Archive" else self.session.roll["title"] + " · " + APP_NAME)
        self.outer.setContentsMargins(*((0, 0, 0, 0) if full_bleed else (34, 20, 34, 20)))
        self.outer.setSpacing(0 if full_bleed else 6)
        self.feedback.setVisible(mode not in ("Loupe", "Darkroom") and not (mode == "Review" and self.zoom))
        if self.page:
            self.page.hide()
            self.page.deleteLater()
        self.page = QWidget()
        self.page.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.outer.addWidget(self.page, 1)
        self.page.setFocus()
        self.feedback.raise_()
        self.message.hide()
        content = QVBoxLayout(self.page)
        if full_bleed:
            content.setContentsMargins(0, 0, 0, 0)
            content.setSpacing(0)
            self.content = content
            return
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(15)
        brand = label(APP_NAME, "brand")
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
        self.content = content

    def archive(self):
        self.setup_page("Archive")
        archive = STORE.summaries()
        if archive.index_error:
            QMessageBox.warning(
                self, tr("Roll Archive"), tr("Could not read unloaded.json. Check the file before you unload, restore or delete a roll.")
            )
        if archive.failures:
            QMessageBox.warning(
                self, tr("Roll Archive"), tr("Could not read one or more rolls. Check the archive files. You can open the other rolls.")
            )
        pending = self.imports.pending
        idle = not pending and self.discovery is None
        sub = templates.labeled_action("", tr("Import Subfolders…"), "")
        sub.setCursor(Qt.CursorShape.PointingHandCursor)
        sub.setEnabled(self.discovery is None)
        bind_safelight_actions({"safelight_subfolders": (sub, self.new_subfolders)})
        if (
            not archive.loaded
            and not archive.unloaded
            and not self.imports.has_status
            and not self.imports.failures
            and not archive.failures
        ):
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
        add.setEnabled(self.discovery is None)
        buttons.addWidget(add)
        heading = QWidget()
        heading.setFixedWidth(ArchiveGrid.CARD_WIDTH * 2 + 24)
        heading.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar = QHBoxLayout(heading)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(label(tr("All rolls"), "title"))
        bar.addStretch()
        self.content.addWidget(heading, 0, Qt.AlignmentFlag.AlignHCenter)
        self.add_import_status(bar)
        if archive.unloaded:
            restore = control(
                "unloaded",
                partial(self.unloaded_rolls, archive.unloaded),
                glyph="archive",
                caption=tr("Unloaded Rolls") + f" ({len(archive.unloaded)})",
            )
            restore.setEnabled(idle)
            bar.addWidget(restore)
        queued = {item.folder for item in pending}
        cards = [self.failure_card(item, reason) for folder, (item, reason) in self.imports.failures.items() if folder not in queued]
        cards.extend(self.import_card(item, j == 0) for j, item in enumerate(pending))
        if not archive.loaded and not cards:
            self.content.addWidget(label(tr("No rolls loaded"), "brand"))
            self.content.addStretch()
            return
        for r in archive.loaded:
            if r.pending > r.proof_failures and not any(key == r.key for key, _ in self.retries):
                try:
                    self._queue_originals(STORE.load(r.key))
                except RollStoreError:
                    traceback.print_exc()
            panel = QWidget()
            col = QVBoxLayout(panel)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(8)
            cover = cover_widget(
                r,
                self.roll_thumbnail(r, (720, 480)),
                ArchiveGrid.CARD_WIDTH,
                partial(self.open_saved_roll, r.key),
                partial(self.open_saved_roll, r.key, failed_only=True),
                partial(self.unload, r),
                enabled=self.discovery is None,
                can_unload=idle and archive.index_error is None and not any(key == r.key for key, _ in self.retries),
            )
            col.addWidget(cover)
            col.addWidget(ArchiveGrid.title(r.title))
            info = label("   /   ".join(filter(None, (r.film, r.camera))), "mono")
            info.setWordWrap(True)
            col.addWidget(info)
            caption = label(roll_caption(r))
            if r.pending:
                self.proof_captions[r.key] = caption
                if r.proof_failures or any(k == r.key for k, _ in self.retry_errors):
                    caption.setText(tr("Retry") + " · " + roll_caption(r))
                else:
                    caption.setText(finishing_count(r.total - r.failed - r.pending, r.total - r.failed))
            caption.setWordWrap(True)
            col.addWidget(caption)
            col.addStretch()
            cards.append(panel)
        self.content.addWidget(ArchiveGrid(cards), 1)

    def open_saved_roll(self, key, *, failed_only=False):
        try:
            roll = STORE.load(key)
        except RollStoreError:
            if self.mode == "Archive":
                self.archive()
            review_ui.notice(self, tr("Could not update the roll. Check the archive files."), [])
            return
        self.open_roll(roll, failed_only=failed_only)

    def roll_thumbnail(self, roll, size=(240, 160)):
        if roll.cover is None:
            return None
        try:
            path = STORE.frame_proof_path(roll.key, roll.cover, roll.cover_settings, preview=roll.cover_preview)
            token = path, file_revision(path), roll.orientation, size
            if token not in self.covers:
                self.covers[token] = pix(proof_image(path, roll.orientation, size))
                if len(self.covers) > 48:
                    self.covers.popitem(last=False)
            self.covers.move_to_end(token)
            return self.covers[token]
        except (OSError, ValueError):
            return None

    def unload(self, roll):
        if self.busy:
            return
        if review_ui.confirm_unload(self, roll, self.roll_thumbnail(roll)):
            self.set_visibility(roll.key, True)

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
                return self.set_visibility(roll.key, False)
            STORE.delete_summary(roll)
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
        if unloaded and self._session is not None and self._session.roll["key"] == key:
            self._session = None
        if unloaded:
            self.imports.dismiss(key)
        self.archive()
        if unloaded:
            review_ui.notice(self, tr("Roll unloaded"), [(tr("Undo"), partial(self.set_visibility, key, False))])
        else:
            show_toast(self, tr("Roll restored"))

    def failure_card(self, item, reason):
        panel = QWidget()
        col = QVBoxLayout(panel)
        col.addWidget(failure_cover(ArchiveGrid.CARD_WIDTH - 20, partial(self.retry_import, item)))
        col.addSpacing(10)
        col.addWidget(ArchiveGrid.title(item.metadata["title"]))
        folder = label(str(item.folder), "mono")
        folder.setToolTip(str(item.folder))
        folder.setText(folder.fontMetrics().elidedText(str(item.folder), Qt.TextElideMode.ElideMiddle, ArchiveGrid.CARD_WIDTH - 28))
        col.addWidget(folder)
        hint = failure_hint(item.folder, reason)
        hint.setWordWrap(True)
        col.addWidget(hint)
        col.addStretch()
        return panel

    def retry_import(self, item):
        if item.folder in self.imports.failures and self.imports.available({item.folder: item.count}):
            self.enqueue([item])

    def import_card(self, item, active):
        meta = item.metadata
        panel = QWidget()
        col = QVBoxLayout(panel)
        waiting = tr("Queued for retry") if item.folder in self.imports.failures else tr("Queued")
        cover = label(tr("Checking scans") if active else waiting)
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
            self.meter = proof_meter()
            col.addWidget(self.meter)
            self.failed_scans = label("")
            self.failed_scans.setStyleSheet(f"color:{IMPORT_ERROR}")
            col.addWidget(self.failed_scans)
            self.draw_progress()
        else:
            col.addWidget(label(tr("{count} frames", count=item.count)))
        col.addStretch()
        return panel

    def proof_progress(self, state):
        self.imports.record(state)
        if self.mode == "Archive":
            self.draw_progress()
        if self.import_status:
            self.import_status.refresh()

    def draw_progress(self):
        state = self.imports.progress
        self.phase.setText(import_phase(state))
        self.failed_scans.setVisible(bool(state.failed))
        self.failed_scans.setText(failed_count(state.failed) if state.failed else "")
        if not state.done:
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
        if self.imports.enqueue(items):
            self.start_import()
        else:
            self.archive()

    def add_proof_status(self, layout):
        if self._finishing_key == self.session.roll["key"]:
            self.proof_status = ProofStatus(self)
            layout.addWidget(self.proof_status)

    def add_import_status(self, layout):
        if not self.imports.has_status:
            return False
        self.import_status = ImportStatus(self.imports, self.open_import, self.can_open_import)
        layout.addWidget(self.import_status.button)
        return True

    def can_open_import(self):
        editor = self.editor
        return not (self.busy or self.discovery or (editor and (editor.table or editor.profiles or editor.crop_flow)))

    def open_import(self):
        if self.imports.last_key and self.can_open_import():
            self.import_status.hide()
            self.open_saved_roll(self.imports.last_key)

    def refresh_import(self):
        if self.mode == "Archive":
            visible = self.import_status and self.import_status.isVisible()
            self.archive()
            if visible and self.import_status:
                self.import_status.show_panel()
        elif self.import_status:
            self.import_status.refresh()

    def start_import(self):
        item = self.imports.begin()
        self.import_worker = Task(partial(background_import, item))
        self.import_worker.progress.connect(self.proof_progress)
        self.import_worker.finished.connect(self.finish_import)
        self.import_worker.start(QThread.Priority.LowPriority)
        self.refresh_import()

    def finish_import(self):
        worker, self.import_worker = self.import_worker, None
        save_failures = self.imports.finish(None if worker.error else worker.result["key"], worker.reason if worker.error else "")
        title = self.imports.last_title
        if worker.error:
            try:
                (ROOT / "last-error.log").write_text(worker.error)
            except OSError:
                traceback.print_exc()
            show_toast(self, tr("Could not import “{title}”.", title=title))
        elif self.mode != "Archive":
            state = self.imports.progress
            message = tr("{title} is ready", title=title)
            if state.failed:
                message = title + " · " + proof_summary(state)
            show_toast(self, message)
        if save_failures:
            try:
                self.imports.save_failures(self.failure_file)
            except OSError:
                traceback.print_exc()
                show_toast(self, tr("Could not save the failed import list. Check disk space and permissions."))
        previews = not worker.error and any("preview_sha256" in f for f in worker.result.get("frames", ()))
        if previews:
            self._queue_originals(worker.result)
        if self.imports.pending:
            self.start_import()
        elif previews and self.mode == "Archive" and self.can_open_import() and not QApplication.activeModalWidget():
            self.open_roll(worker.result)
        else:
            self.refresh_import()

    def new(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Import Roll"))
        if folder:
            self.metadata(Path(folder))

    def new_subfolders(self):
        if self.discovery is not None:
            return
        folder = QFileDialog.getExistingDirectory(self, tr("Import Subfolders as Rolls"))
        if not folder:
            return
        self.imports.search_folder = Path(folder)
        self.discovery = Task(lambda _: scan_subfolders(self.imports.search_folder))
        self.discovery.finished.connect(self.found_folders)
        self.discovery.start()
        self.archive()
        show_toast(self, tr("Checking scans"))

    def found_folders(self):
        task, self.discovery = self.discovery, None
        folder, self.imports.search_folder = self.imports.search_folder, None
        self.archive()
        if task.error:
            (ROOT / "last-error.log").write_text(task.error)
            return show_toast(self, tr("Could not import “{title}”.", title=folder.name))
        if not task.result:
            return show_toast(self, tr("No supported scans found."))
        self.metadata(next(iter(task.result)), batch=task.result)

    def metadata(self, path, *, batch=None):
        if path:
            sources = batch or {path: len(files_at(path))}
            if not any(sources.values()):
                return show_toast(self, tr("No supported scans found."))
            batch = self.imports.available(sources)
            if not batch:
                return show_toast(self, tr("This folder is already in the queue."))
            path = next(iter(batch))
        dialog = RollDialog(self, path, {} if path else self.session.roll, batch=batch)
        if dialog.exec():
            if path:
                self.enqueue(dialog.pending_rolls())
            else:
                candidate = self.session.roll.copy()
                candidate.update(dialog.values())
                if self._run_review(self.session.replace_roll, candidate):
                    self.sheet()
        dialog.deleteLater()

    def _run_review(self, command, *args):
        try:
            return command(*args)
        except OSError:
            QMessageBox.warning(self, tr("Review"), tr("Could not save the review. Check the available disk space and try again."))
            return False

    def open_roll(self, roll: RollData, *, failed_only=False):
        session = self._run_review(partial(ReviewSession, failed_only=failed_only), roll, STORE.save)
        if not session:
            return
        self.imports.dismiss(roll["key"])
        self._session = session
        self._finishing_key = roll["key"] if self._queue_originals(roll) else None
        self.show_marks = True
        self.sheet_position = 0
        self.sheet_area = None
        self.thumbs = {}
        self.zoom = False
        self._show_review()
        if failed_only and self.sheet_area and session.state.filter == "Failed":
            self.focus_frame(session.state.index)

    @property
    def session(self) -> ReviewSession:
        if self._session is None:
            raise RuntimeError("No roll is open")
        return self._session

    def dismiss_notice(self):
        if self.notice is not None:
            self.notice.hide()
            self.notice.deleteLater()
            self.notice = None

    def thumbnail_key(self, i):
        f = self.session.frames[i]
        saved = latest_settings(f)
        return (
            saved_orientation(saved),
            f["status"] if self.show_marks else "",
            saved.get("crop_proof_sha256", f.get("proof_sha256", f.get("preview_sha256"))),
        )

    def thumbnail(self, i):
        token = self.thumbnail_key(i)
        if i not in self.thumbs or self.thumbs[i][0] != token:
            self.thumbs[i] = (token, pix(proof(self.session.roll, i, (650, 432), self.show_marks)))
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
        self.setup_page("Review")
        self.picture = Photo(pix(proof(self.session.roll, state.index, (1800, 1500))))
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

    def turn(self, action):
        action = OrientationAction(action)
        name = {
            OrientationAction.ROTATE_LEFT: tr("Rotate left"),
            OrientationAction.ROTATE_RIGHT: tr("Rotate right"),
            OrientationAction.FLIP_HORIZONTAL: tr("Flip horizontal"),
            OrientationAction.FLIP_VERTICAL: tr("Flip vertical"),
        }[action]
        targets = [self.edit_index] if self.mode == "Darkroom" else self.session.orientation_targets()
        drafts = []
        for i in targets:
            draft = EditDraft.start(self.session.roll, i)
            orientation = saved_orientation(draft.settings).changed(action)
            drafts.append(draft.propose(dict(draft.settings, q=orientation.quarter_turns, m=orientation.mirror)))
        if not self._commit_edits(name, drafts):
            return
        if self.mode == "Darkroom":
            self.edit(self.edit_index, self.queue)
        else:
            self._show_review()

    def _commit_edits(self, name, drafts, *, restore=False):
        try:
            candidate = prepare_edits(self.session.roll, name, drafts, restore=restore)
        except StaleEdit:
            return False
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
            title = tr("Edit Note…") if self.session.frames[i]["note"] else tr("Add Note…")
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
        if not reset and review_ui.refresh_sheet(self):
            self.dismiss_notice()
            return
        if self.sheet_area is not None:
            self.sheet_position = self.sheet_area.verticalScrollBar().value()
        if reset:
            self.sheet_position = 0
        self.zoom = False
        self.setup_page("Review")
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

    def _queue_originals(self, roll):
        pending = False
        for i, frame in enumerate(roll["frames"]):
            if "preview_sha256" not in frame:
                continue
            pending = True
            token = roll["key"], i
            if not frame.get("proof_failed") and token not in self.retry_errors:
                self.retries.setdefault(token, frame)
        if self.retries and self.retry_worker is None:
            self._start_retry()
        return pending

    def retry(self, i):
        frame = self.session.frames[i]
        token = self.session.roll["key"], i
        if ("error" not in frame and "preview_sha256" not in frame) or token in self.retries:
            return
        self.retry_errors.pop(token, None)
        self.retries[token] = frame
        if self.proof_status is not None:
            self.proof_status.refresh()
        if self.mode == "Contact sheet":
            self._draw_sheet()
        if self.retry_worker is None:
            self._start_retry()

    def _start_retry(self):
        frame = next(iter(self.retries.values()))
        self.retry_worker = Task(partial(background_retry, frame))
        self.retry_worker.finished.connect(self._finish_retry)
        self.retry_worker.start(QThread.Priority.LowPriority)

    def _finish_retry(self):
        worker, self.retry_worker = self.retry_worker, None
        token = next(iter(self.retries))
        key, index = token
        original = self.retries.pop(token)
        session = self._session if self._session and self._session.roll["key"] == key else None
        if "preview_sha256" in original:
            self._finish_original(token, original, worker, session)
            if self._close_after_proof:
                self.retries.clear()
                self.close()
                return
            if self.retries and self.retry_worker is None:
                self._start_retry()
            return
        name = original["asset"]["name"]
        message = ""
        if worker.error:
            message = tr("Could not read {name}. Check the file and retry.", name=name)
        else:
            try:
                # Merge the proof into the latest marks and edits, even after a roll switch.
                roll = session.roll if session else STORE.load(key)
                if index < len(roll["frames"]) and roll["frames"][index] == original:
                    candidate = STORE.prepare_retry(roll, index, worker.result)
                    if session:
                        session.replace_roll(candidate)
                    else:
                        STORE.save(candidate)
                else:
                    session = None
            except (OSError, ValueError):
                message = tr("Could not save the proof for {name}. Check the available disk space and try again.", name=name)
        if message:
            self.retry_errors[token] = message
        if self.mode == "Archive":
            self.refresh_import()
        elif session:
            if self.mode == "Contact sheet":
                self._draw_sheet()
            elif self.mode == "Review" and not self.zoom:
                self.review_counts.setText(review_ui.review_counts(session))
            if message:
                show_toast(self, message)
            else:
                show_toast(self, tr("Frame {number} is ready for review.", number=f"{index + 1:02}"))
        if self.retries and self.retry_worker is None:
            self._start_retry()

    def _finish_original(self, token, original, worker, session):
        key, index = token
        try:
            # The worker only owns the render. Marks and edit history belong to the current roll.
            roll = session.roll if session else STORE.load(key)
            frame = roll["frames"][index]
            if frame["asset"] != original["asset"] or frame.get("preview_sha256") != original["preview_sha256"]:
                return
            # A roll switch reads tuples back from JSON as lists.
            if json.dumps(frame["config"], sort_keys=True) != json.dumps(original["config"], sort_keys=True):
                return
            if worker.error:
                failed = frame.copy()
                failed["proof_failed"] = True
                candidate = with_frame_updates(roll, {index: failed})
            else:
                candidate = STORE.prepare_retry(roll, index, worker.result)
            if session:
                session.replace_roll(candidate)
            else:
                STORE.save(candidate)
            if not worker.error:
                STORE.discard_preview(key, index, original["preview_sha256"])
        except (OSError, ValueError, IndexError):
            candidate = None
            self.retry_errors[token] = tr(
                "Could not save the proof for {name}. Check the available disk space and try again.", name=original["asset"]["name"]
            )
        if self._close_after_proof:
            return
        self.original_finished.emit(key, index)
        if candidate and key == self.imports.last_key and not any("preview_sha256" in f for f in candidate["frames"]):
            self.imports.proofs_ready(key)
            if self.import_status:
                self.import_status.refresh()
        if self.mode == "Archive":
            caption = self.proof_captions.get(key)
            if caption is None or not any(k == key for k, _ in self.retries):
                self.refresh_import()
            elif not candidate or any(f.get("proof_failed") for f in candidate["frames"]) or any(k == key for k, _ in self.retry_errors):
                caption.setText(tr("Retry"))
            else:
                readable = [f for f in candidate["frames"] if "error" not in f]
                caption.setText(finishing_count(sum("preview_sha256" not in f for f in readable), len(readable)))
        elif session and self.proof_status is not None:
            self.proof_status.refresh()

    def edit(self, i, queue=None):
        self.edit_index = i
        self.session.clear_selection()
        self.queue = queue or [i]
        self.setup_page("Darkroom")
        initial = pix(proof(self.session.roll, i, (1600, 1600)))
        self.editor = Editor(self, initial, self.tools_position)
        self.picture = self.editor.desk
        self.content.addWidget(self.editor, 1)

    def step(self, n):
        if not self.editor.table and len(self.queue) > 1:
            self.edit(self.queue[(self.queue.index(self.edit_index) + n) % len(self.queue)], self.queue)

    def change(self, name, settings, draft=None):
        draft = draft or EditDraft.start(self.session.roll, self.edit_index)
        if settings != draft.settings:
            self._commit_edits(name, [draft.propose(settings)])
        self.editor.refresh()

    def commit_crop(self, draft, data):
        from safelight_app.crop import proof_settings

        if not draft.matches(self.session.roll):
            return False
        row = self.session.frames[draft.index]
        name = tr("Crop Frame")
        if "negpy_v1" in proof_settings(row, draft.settings):
            try:
                with STORE.stage_crop_proof(draft.key, draft.index, data) as digest:
                    saved = dict(draft.settings, crop_proof_sha256=digest)
                    if not self._commit_edits(name, [draft.propose(saved)]):
                        return False
            except OSError:
                return False
        elif not self._commit_edits(name, [draft]):
            return False
        self.editor.proof = pix(proof(self.session.roll, draft.index, (1600, 1600)))
        return True

    def baseline(self):
        self.editor.toggle_proof()

    def history(self):
        draft = EditDraft.start(self.session.roll, self.edit_index)
        frame = self.session.frames[self.edit_index]
        hist = frame["history"]
        d = SafelightDialog(self, tr("Compare Prints"))
        d.resize(min(920, self.width() - 40), 570)
        content = d.body
        boxes = [version_selector(hist) for _ in range(2)]
        boxes[1].setCurrentIndex(len(hist) - 1)
        stamps = [label("") for _ in boxes]
        for stamp in stamps:
            stamp.setStyleSheet(f"color:{SECONDARY}")
        line(content, *boxes)
        stamp_row = line(content, *stamps)
        stamp_row.setStretch(0, 1)
        stamp_row.setStretch(1, 1)
        photos = [Photo(QPixmap(2, 2)), Photo(QPixmap(2, 2))]
        choices = []
        for photo in photos:
            choice = templates.labeled_toggle("", "", False, description("choose_version"))
            choice.setObjectName("historyChoice")
            choice.setMinimumHeight(132)
            choice.setMaximumHeight(QWIDGETSIZE_MAX)
            choice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
            choice.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            choice.setCursor(Qt.CursorShape.PointingHandCursor)
            choice.setStyleSheet(f"""
                QPushButton {{border:2px solid transparent;border-radius:6px;padding:0}}
                QPushButton:hover {{background:#343331}}
                QPushButton:checked {{border-color:{FOCUS};background:#3a342c}}
                QPushButton:focus {{border-color:{PAPER}}}
            """)
            photo.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            QVBoxLayout(choice).addWidget(photo)
            choices.append(choice)
        line(content, *choices)
        caption = self.session.roll["title"] + " · " + tr("Frame {number}", number=f"{self.edit_index + 1:02}")
        hint = ElidedLabel(caption)
        hint.setTextFormat(Qt.TextFormat.PlainText)
        hint.setToolTip(caption)
        hint.setStyleSheet(f"color:{SECONDARY}")
        action = d.footer(description("restore_version"), safe_cancel=True, hint=hint)
        action.setObjectName("restoreVersion")
        action.setToolTip(tr("Restore this version"))
        live = self.editor.live
        previews = PreviewQueue(d, pool=live.pool)

        def select(side=None):
            for i, choice in enumerate(choices):
                choice.setChecked(i == side)
            action.setEnabled(side is not None)
            action.setText(description("restore_version") if side is None else tr("Restore V{index}", index=boxes[side].currentIndex()))

        def restore():
            side = next((i for i, choice in enumerate(choices) if choice.isChecked()), None)
            if side is None:
                return
            index = boxes[side].currentIndex()
            proposal = draft.propose(hist[index]["settings"])
            if self._commit_edits(tr("Restored V{index}", index=index), [proposal], restore=True):
                d.accept()
                self.edit(self.edit_index, self.queue)

        action.clicked.connect(restore)
        for side, choice in enumerate(choices):
            choice.clicked.connect(lambda checked, i=side: select(i))

        def refresh(side, index):
            select()
            choices[side].setEnabled(False)
            stamp = edit_time(hist[index], index == len(hist) - 1)
            stamps[side].setText(stamp)
            boxes[side].setAccessibleName(boxes[side].toolTip() + " " + stamp)
            choices[side].setAccessibleName(boxes[side].currentText() + " " + stamp)
            saved = hist[index]["settings"]
            photo = photos[side]
            photo.show_message(tr("Preparing proof…"))

            def failed(error):
                if boxes[side].currentIndex() == index:
                    photo.show_message(tr("Preview failed: {error}", error=error))

            def ready(data):
                if boxes[side].currentIndex() != index:
                    return
                image = QPixmap.fromImage(data)
                if not image.isNull():
                    photo.show_photo(image)
                    choices[side].setEnabled(True)
                else:
                    photo.show_message(tr("Preview failed"))

            if index == 0:
                row = self.session.frames[draft.index]
                if "preview_sha256" in row:
                    if row.get("proof_failed") or (draft.key, draft.index) in self.retry_errors:
                        photo.show_message(tr("Proof failed for frame {number}", number=f"{draft.index + 1:02}"))
                    return
                path = STORE.proof_path(draft.key, draft.index)
                if path.is_file():
                    previews.request(str(side), path, partial(QImage, str(path)), ready, failed)
                    return
            key = (draft.key, draft.index, preview_key(frame, saved, 900))
            previews.request(str(side), key, partial(live.renderer.render, frame, saved, 900), ready, failed)

        def original_ready(key, index):
            if (key, index) == (draft.key, draft.index):
                for side, box in enumerate(boxes):
                    if box.currentIndex() == 0:
                        refresh(side, 0)

        for side, box in enumerate(boxes):
            box.currentIndexChanged.connect(partial(refresh, side))
            refresh(side, box.currentIndex())
        self.original_finished.connect(original_ready)
        try:
            d.exec()
        finally:
            self.original_finished.disconnect(original_ready)
            previews.cancel()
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
        if destination.startswith(private) or any(
            destination == str(Path(f["asset"]["path"]).resolve()).casefold() for f in self.session.frames
        ):
            QMessageBox.warning(self, tr("Save"), tr("Save a new file outside the Safelight archive."))
            return
        self.work(
            tr("Saving {name}", name=p.name),
            lambda _: atomic(p, fn()),
            lambda _: show_toast(self, tr("Saved {name}", name=p.name)),
        )

    def jpeg(self):
        frame = self.session.frames[self.edit_index]
        self.output(f"Safelight-{self.edit_index + 1:02}.jpg", "jpg", lambda: develop(frame, latest_settings(frame), 0))

    def export(self):
        from safelight_print_ui import PrintDialog

        if not self.busy:
            roll = self.session.roll
            if any("preview_sha256" in frame for frame in roll["frames"]):
                show_toast(self, tr("Wait for the original proofs before printing the sheet."))
                return
            frames = []
            for i, frame in enumerate(roll["frames"]):
                try:
                    present = STORE.frame_proof_path(roll["key"], i, latest_settings(frame)).is_file()
                except OSError:
                    present = False
                frames.append(frame if present else dict(frame, error="missing"))
            PrintDialog(self, dict(roll, frames=frames), proof).exec()

    def keyPressEvent(self, e):
        if not self.handle_key(e):
            super().keyPressEvent(e)

    def handle_key(self, e):
        if self.busy or self.mode == "Archive":
            return False
        if self.editor:
            flow = self.editor.crop_flow
            if self.focusWidget() is self.editor.desk.entry or (flow and flow.view and flow.view.editing_angle):
                return False
        action = safelight_shortcut(e)
        if not action:
            if self.editor and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                plain = QKeyEvent(e.type(), e.key(), e.modifiers() & ~Qt.KeyboardModifier.ShiftModifier)
                return self.editor.large_step(safelight_shortcut(plain))
            return False
        if action == "feedback":
            self.report()
            return True
        if self.mode == "Darkroom":
            if self.editor.handle(action):
                return True
            if action in review_ui.ORIENTATION:
                self.turn(review_ui.ORIENTATION[action])
                return True
            return False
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
    app.setApplicationName(APP_NAME)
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
