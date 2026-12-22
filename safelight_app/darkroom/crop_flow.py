"""A frame crop stays local until its Straight Proof is ready."""

from functools import partial

from negpy.kernel.system.i18n import tr
from safelight_app import crop
from safelight_app.controls import action_tip
from safelight_app.edits import EditDraft
from safelight_app.previews import PreviewQueue, preview_key
from safelight_view import SafelightAlert
from safelight_review import ORIENTATION

from .crop import CropView
from .widgets import photo, symbol


class CropFlow:
    def __init__(self, editor):
        self.editor = editor
        self.view = None
        self.pose = None
        self.rendering_pose = False
        self.row = editor.row
        self.draft = EditDraft.start(editor.host.session.roll, editor.index)
        self.queue = PreviewQueue(editor, pool=editor.live.pool, budget=0)

    def open(self):
        editor = self.editor
        editor.crop_flow = self
        editor.desk.setEnabled(False)
        editor.mode(True)
        self.sync()
        saved = crop.uncropped(self.row, self.draft.settings)

        def work():
            image = editor.live.renderer.render(self.row, saved, 1600)
            return image, crop.frame_box(self.row, self.draft.settings)

        self.queue.request("crop", preview_key(self.row, saved, 1600), work, self.loaded, self.failed)

    def loaded(self, data):
        raw, box = data
        try:
            image = photo(raw)
        except ValueError as error:
            self.failed(str(error))
            return
        editor = self.editor
        self.view = view = CropView(editor, image, box)
        editor.stack.addWidget(view)
        editor.stack.setCurrentWidget(view)
        self.pose = view.orientation, view.angle_degrees
        view.changed.connect(self.changed)
        view.detect.connect(self.detect)
        view.retry.connect(self.apply)
        view.setFocus()
        self.sync()

    def working(self):
        return crop.rotated(self.row, self.draft.settings, *self.pose)

    def changed(self):
        if self.editor.crop_flow is not self:
            return
        self.sync()
        pose = self.view.orientation, self.view.angle_degrees
        if self.pose == pose:
            return
        self.pose = pose
        self.rendering_pose = True
        saved = crop.uncropped(self.row, self.working())

        def update(data, latest):
            if self.editor.crop_flow is self and (latest or pose[0] == self.pose[0]):
                try:
                    self.view.set_image(photo(data))
                except ValueError as error:
                    self.failed(str(error))
                    return
                if latest:
                    self.rendering_pose = False
                    if self.view.busy:
                        self.write_proof()

        self.editor.live.request(self.row, saved, 1600, update, self.failed)

    def sync(self):
        editor = self.editor
        view = self.view
        waiting = view is None or view.busy
        editor.updating.setText(tr("Rendering print…") if view is None else tr("Updating Straight Proof…"))
        editor.updating.setVisible(waiting)
        editor.compare.setVisible(not waiting)
        editor.trial[1].setVisible(not waiting)
        editor.apply.setVisible(not waiting)
        if view is not None:
            text = tr("Adjust Crop") if view.preview else tr("Preview")
            if editor.compare.text() != text:
                editor.compare.setText(text)
                editor.compare.setAccessibleName(text)
                action_tip(editor.compare, text, "loupe")
                editor.compare.setIcon(symbol("eye"))
            editor.compare.setEnabled(not view.detecting)
            editor.apply.setEnabled((view.has_changes() or view.has_pending_angle()) and not view.detecting and not view.busy)

    def detect(self):
        self.sync()
        self.queue.request(
            "crop",
            "detect",
            partial(crop.detect_from_live, self.row, self.working(), self.editor.live.renderer),
            self.detected,
            self.failed,
        )

    def detected(self, box):
        self.view.set_detected(box)
        self.sync()

    def preview(self):
        if self.view and not self.view.busy and not self.view.detecting:
            self.view.set_preview(not self.view.preview)
            self.sync()

    def apply(self):
        view = self.view
        if view is None or view.busy or view.detecting:
            return
        view.finish_angle()
        if not view.has_changes():
            return
        view.set_preview(True)
        view.set_busy(True)
        self.sync()
        self.editor.cancel.setFocus()
        # The final preview fixes the size of a locked crop after NegPy trims the corners.
        if not self.rendering_pose:
            self.write_proof()

    def write_proof(self):
        working, box = self.working(), self.view.box

        def work():
            saved = crop.crop_settings(self.row, working, box)
            return saved, self.editor.live.proof(self.row, saved)

        self.queue.request("crop", "proof", work, self.finish, self.failed)

    def finish(self, result):
        saved, data = result
        editor = self.editor
        if editor.crop_flow is not self:
            return
        if not editor.host.commit_crop(self.draft.propose(saved), data):
            self.failed("")
            return
        self.close()
        editor.desk.center()
        editor.refresh()
        editor.desk.notice(tr("Straight Proof updated."))

    def failed(self, message):
        if self.editor.crop_flow is not self:
            return
        self.rendering_pose = False
        if self.view is None:
            self.close()
            SafelightAlert.warning(self.editor.host, tr("Preview failed"), message)
        elif self.view.detecting:
            self.detected(None)
        else:
            self.view.set_preview(False)
            self.view.show_error(tr("Could not update the proof. The saved print is unchanged."))
            self.sync()

    def cancel(self):
        view = self.view
        if view and view.busy:
            self.queue.cancel()
            view.set_busy(False)
            view.set_preview(False)
            self.sync()
        else:
            self.close()

    def close(self):
        self.queue.cancel()
        self.queue.deleteLater()
        editor = self.editor
        editor.desk.setEnabled(True)
        editor.crop_flow = None
        editor.updating.hide()
        editor.mode(False)
        if self.view:
            editor.stack.removeWidget(self.view)
            self.view.deleteLater()
        editor.host.page.setFocus()

    def handle(self, action, delta):
        view = self.view
        if action == "escape":
            if view and view.close_help():
                return
            if view and view.busy:
                self.cancel()
            elif view and view.preview:
                self.preview()
            elif view and view.detecting:
                self.queue.cancel()
                view.cancel_detection()
                self.sync()
            elif view and view.rotating:
                view.leave_rotation()
            else:
                self.cancel()
        elif view and not view.busy and not view.detecting:
            if action == "loupe":
                self.preview()
            elif action == "accept":
                self.apply()
            elif not view.preview:
                if action in ORIENTATION:
                    view.turn(ORIENTATION[action])
                elif action == "crop_rotate" and not view.rotating:
                    view.rotate.click()
                elif view.rotating:
                    if delta and delta[0]:
                        view.rotate_step((1 if delta[0] > 0 else -1) * (0.01 if abs(delta[0]) == 10 else 0.1))
                    elif action == "crop_back":
                        view.leave_rotation()
                    elif action == "crop_level":
                        view.rotation.level.click()
                    elif action == "crop_zero":
                        view.reset_rotation()
                    elif action in ("crop_angle", "crop_degrees"):
                        view.rotation.entry.setFocus()
                elif delta and not view.aspect.hasFocus():
                    view.nudge(*delta)
                elif action in ("keys", "crop_help"):
                    view.info.click()
                elif action == "crop_grid":
                    view.grid.click()
                elif action == "crop_auto":
                    view.auto.click()
                elif action == "crop_reset":
                    view.reset()
                elif action == "crop_aspect":
                    view.aspect.setCurrentIndex(1 - view.aspect.currentIndex())
