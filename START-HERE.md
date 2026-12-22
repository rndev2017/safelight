# Safelight for Mac • local beta 0.1

Open the extracted folder and double-click **Install.command**. This developer build compiles locally and opens a desktop application. No server, browser, or NegPy installation is needed. Everything is user-local.

## Installation

1. Use a recent macOS version with an internet connection and several GB of free space. The local build and launch checks cover Apple Silicon. Intel remains untested and may lack prebuilt dependencies, particularly rawpy.
2. If Apple's Command Line Tools prompt appears, finish that installation and reopen Install.command. Keep the Terminal window open until the build finishes. For a visible command log you can also type `/bin/bash ` in Terminal, drag Install.command into the window and press Return.
3. The script downloads checksum-pinned uv and Rust installer binaries, installs Python 3.13 and Rust, builds the Rust extension, runs synthetic engine and UI checks, and compiles a local launcher. It does not use sudo or modify shell startup files. It creates a locally ad-hoc-signed app, without Apple notarization. If installation fails, inspect `~/Library/Application Support/Safelight/install.log`. Startup diagnostics go to launch.log in the same directory.
4. Open **Safelight** from your Home folder’s Applications directory. Keep the private runtime in Application Support. It is not embedded in the launcher. The original ZIP and extraction directory can be archived after a successful installation.

## First roll

- Use a copy of a small folder of consecutive negative scans, ideally 3–6 CR3 or TIFF files from one film stock. Exclude positives, unrelated images, and existing exports. Originals remain linked at their current path. Existing NegPy edits are not imported.
- Choose **Import Roll…** for one folder or **Import Subfolders…** for a group of rolls. Check the title and date. Select Color or B&W for each roll.
- In **Date shot**, type 12142026 to enter 12/14/2026. You can also paste 2026-12-14 or choose a date from the calendar.
- Search for a film stock, camera or lens. Type a name if it is missing. **Remove from Batch** skips a folder without changing its files.
- Turn off **Detect frame edges automatically** to keep the full scan. Click **Prepare Proofs**. You can add folders while Safelight prepares the rolls in order.
- Open another roll to review or edit it during import. Click **Importing** to check progress. When the proofs are ready, click **Import complete**, then **Open Roll**.
- Click **Unload…** to hide a roll. Safelight keeps all files in place. Click **Undo** immediately or choose **Unloaded Rolls** and **Restore** later.
- If Safelight cannot read a roll, you can still open the other rolls. Check the archive files before you restore a backup.
- If a proof fails, click **Retry** on the contact sheet. Check the available disk space if Safelight cannot save it.
- In **Unloaded Rolls**, the trash icon opens a confirmation. **Delete Roll** permanently removes the proofs, marks, notes and edit history. Safelight keeps the original scans and exports.
- Use **Clear Mark** above the photo to return a frame to Unreviewed. Choose **Add Note…** or **Edit Note…** on a rejected frame.
- Use **Start Guided Review** or **Continue Guided Review** to review undecided frames. Press K to keep or X to reject. Press N after X to add a private note. Press Z to undo the last decision.
- Use ← and → to browse without marking a frame. Press [ or ] to rotate. Press H to flip horizontally or V to flip vertically. Press ? to search by action or key. Press Esc to clear a search, then Esc again to close the window.
- Open **Contact Sheet** to filter the roll. Hover over a marked frame to change its decision, clear the mark or edit that frame. Press Space to inspect it. Press [ or ] to rotate. Use **Select** to turn several frames together.
- Choose **Clear Marks** to return the selected frames to Unreviewed. Press Z to restore the group. **Deselect All** keeps the marks.
- Open **Print Sheet…** in the three-dot menu. All can include grease marks. Keepers always prints clean and preserves the frame numbers. The preview uses 35 mm film strips on dark paper. Choose the same paper size in Safelight and the print dialog. Check each page, then print or save a PDF. With no printer, Safelight opens a PDF save dialog.
- Choose **Edit Keepers**. Drag the toolbar by its dotted handle. Drag the print to pan. Hold Command and scroll to zoom.
- If the scan includes the film border, open **Crop Frame** beside Rotate and Flip. Choose **Auto Crop**. Drag an edge to adjust it or drag inside to move the box.
- Choose **Rotate** to turn or flip the picture. To straighten it, select **Level** and draw along the horizon. Drag the scale to refine the angle. Choose **Crop** to adjust the edges. Press Space to preview.
- Click **Apply** to update this frame’s Straight Proof on the contact sheet. Safelight keeps your print adjustments and the roll’s exposure and color. Press Space in the editor to compare the print with the proof at the same crop.
- Choose **Profile** to compare digital prints, papers or print film. Choose Black & White to print a color negative in B&W. Apply saves one version for this frame. Roll Default restores the original profile and keeps other adjustments.
- Select a control under **Print**, **Color** or **Finish**. Drag the scale to see the print change. Release it for a sharper preview and one saved version.
- Hold Shift for small changes or Option for large changes. Click a number to type a value. Double-click the scale to reset the selected control.
- In **Print**, select **Overall**, **Shadows** or **Highlights**. In **Color**, switch between **Balance** and **Filters**. Yellow shares the Warmth setting. Magenta shares the Tint setting.
- Open **Test Strip** or **Color Wheel**. Select a preview. In **Loupe**, move the box to compare the same detail in each print.
- Switch to **Full Frames** to see the complete photographs. Choose **Compare** and drag the divider. Hold Space to see the current print.
- Choose **Apply** to save tone and color together. **Cancel** discards the preview. The clock opens **Compare Prints**. **Export…** saves a full-size JPEG.
- Use this version of Safelight to open rolls with saved crops. Earlier versions can show the wrong proof. They cannot open a roll after you save a comparison or an extended adjustment.
- In **Compare Prints**, choose a version on either side while previews load. Choose V0 to see the original framing. Restoring a version keeps all later edits in History.
- Metadata, decisions, history and cached proofs are in `~/Library/Application Support/Safelight/rolls`. Keep the scans in place to edit and export. Back up both. Removing the launcher leaves this data alone.

## Report a problem

Click the speech bubble or press **Option+Command+F**. Draw on the screenshot or type a note. Use **Undo Mark** to remove the last stroke. Click **Save** to keep the report or **Cancel** to discard it.

Choose **Feedback → View All Feedback…** in the menu bar to read your reports and see the marked screenshots.

Safelight stores reports in `~/Library/Application Support/Safelight/feedback.json`. Each entry includes the view, frame number when available, time, note and a relative path to a PNG in `feedback/`. The screenshot includes visible photos and file names. Nothing uploads to GitHub.

To report a bug to the project, [open an issue on GitHub](https://github.com/rndev2017/safelight/issues/new/choose). Remove private photos, file paths and notes first.

## Scope and source

This is an early test build. Safelight uses NegPy’s live previews and the GPU when available. The first preview can take longer while Safelight reads the scan. You can cancel a comparison while Safelight prepares the previews. Unreadable scans may require a fresh import. Profile, Color and Finish are a subset of NegPy. No dust repair UI, advanced masks, ICC monitor validation, or TIFF print export yet.

Read safelight_desktop.py for the Qt app, safelight_engine.py for the processing bridge, and Install.command and Launcher.m for Mac setup. The original browser experiment (safelight.py and safelight_ui.html) is included for reference and is excluded from the installed app. The [upstream README](README.negpy.md) describes NegPy's own desktop app.

Built from NegPy 0.71.1, upstream archive 95003af8f82a1f9e2fc284b3456f0b4cbff2e667. Safelight additions dated 2026-12-21 use GPL-3.0. See LICENSE, NOTICE.md, and Newsreader-OFL.txt.

### Repeat the checks

From the extracted source folder with uv, Python 3.13 and Rust 1.99 available, run

```sh
uv sync --frozen --python 3.13
uv run python check_engine.py
uv run python check_desktop.py
SAFELIGHT_HOME="$PWD/user/safelight-dev" uv run python safelight_desktop.py
```

The first two test programs use temporary directories and synthetic gradients. They exercise conversion, review, persistence, and export. They do not validate the color or crop of real scans.

The last command opens a separate development library. The installed app runs a private copy of the source. Quit Safelight and run `Install.command` again to install your changes.
