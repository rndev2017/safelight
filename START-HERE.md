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
- Search for a film stock, camera or lens. Type a name if it is missing. **Remove from Batch** skips a folder without changing its files.
- Turn off **Detect frame edges automatically** to keep the full scan. Click **Prepare Proofs**. You can add folders while Safelight prepares the rolls in order.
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
- Choose **Edit Keepers**. Release a slider to see the adjustment. Density and contrast use relative values. Check **Show proof** and **History & compare** before saving a full-size JPEG.
- Metadata, decisions, history and cached proofs are in `~/Library/Application Support/Safelight/rolls`. Keep the scans in place to edit and export. Back up both. Removing the launcher leaves this data alone.

## Report a problem

Click the speech bubble or press **Option+Command+F**. Draw on the screenshot or type a note. Use **Undo Mark** to remove the last stroke. Click **Save** to keep the report or **Cancel** to discard it.

Choose **Feedback → View All Feedback…** in the menu bar to read your reports and see the marked screenshots.

Safelight stores reports in `~/Library/Application Support/Safelight/feedback.json`. Each entry includes the view, frame number when available, time, note and a relative path to a PNG in `feedback/`. The screenshot includes visible photos and file names. Nothing uploads to GitHub.

To report a bug to the project, [open an issue on GitHub](https://github.com/rndev2017/safelight/issues/new/choose). Remove private photos, file paths and notes first.

## Scope and source

This is an early test build. It uses CPU rendering and may take time on large rolls. Rendering blocks further edits until complete. Multiple previews and history comparisons can be slow. Unreadable scans may require a fresh import. Paper, Look, and Finish are a subset of NegPy. No dust repair UI, advanced masks, ICC monitor validation, or TIFF print export yet. Real Canon RAW scans still need testing.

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
