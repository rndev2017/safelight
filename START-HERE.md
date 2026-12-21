# Safelight for Mac • local beta 0.1

Open the extracted folder and double-click **Install.command**. This developer build compiles locally and opens a desktop application. No server, browser, or NegPy installation is needed. Everything is user-local.

## Installation

1. Use a recent macOS version with an internet connection and several GB of free space. The local build and launch checks cover Apple Silicon. Intel remains untested and may lack prebuilt dependencies, particularly rawpy.
2. If Apple's Command Line Tools prompt appears, finish that installation and reopen Install.command. Keep the Terminal window open until the build finishes. For a visible command log you can also type `/bin/bash ` in Terminal, drag Install.command into the window and press Return.
3. The script downloads checksum-pinned uv and Rust installer binaries, installs Python 3.13 and Rust, builds the Rust extension, runs synthetic engine and UI checks, and compiles a local launcher. It does not use sudo or modify shell startup files. It creates a locally ad-hoc-signed app, without Apple notarization. If installation fails, inspect `~/Library/Application Support/Safelight/install.log`. Startup diagnostics go to launch.log in the same directory.
4. Open **Safelight** from your Home folder’s Applications directory. Keep the private runtime in Application Support. It is not embedded in the launcher. The original ZIP and extraction directory can be archived after a successful installation.

## First roll

- Use a copy of a small folder of consecutive negative scans, ideally 3–6 CR3 or TIFF files from one film stock. Exclude positives, unrelated images, and existing exports. Originals remain linked at their current path. Existing NegPy edits are not imported.
- Choose **Import Roll…** and check the title and date. Choose **Color** or **B&W**. Safelight does not process slides.
- Search for the film stock, camera and lens. You can enter a name that is missing from the list.
- Turn off **Detect frame edges automatically** to keep the full scan. Click **Prepare Proofs**. The archive shows the first proof and counts the completed proofs.
- Click **Unload…** on a roll to hide it. Safelight records its ID in `unloaded.json` and leaves all files in place. Choose **Restore** in the archive to bring it back with its edits. Importing the folder again creates a separate roll.
- Review with K or X. Press N after X for a note, Z to undo, and [ or ] to rotate. Use the contact sheet at any time. Checkboxes select a batch for orientation changes. The light outline marks the active frame for review and single-image export.
- Choose **Edit keepers**. Adjustments render after slider release. Density and contrast are relative control values, not calibrated stops. Use Show proof and History & compare before saving a full-size JPEG. Export also makes marked or clean US Letter PDF sheets.
- Metadata, decisions, history and cached proofs are in `~/Library/Application Support/Safelight/rolls`. Keep the scans in place to edit and export. Back up both. Removing the launcher leaves this data alone.

## Report a problem

Click the speech bubble or press **Option+Command+F**. Draw on the screenshot or type a note. Use **Undo Mark** to remove the last stroke. Click **Save** to keep the report or **Cancel** to discard it.

Choose **Feedback → View All Feedback…** in the menu bar to read your reports and see the marked screenshots.

Safelight stores reports in `~/Library/Application Support/Safelight/feedback.json`. Each entry includes the view, frame number when available, time, note and a relative path to a PNG in `feedback/`. The screenshot includes visible photos and file names. Nothing uploads to GitHub.

## Scope and source

This is an early test build. It uses CPU rendering and may take time on large rolls. Rendering blocks further edits until complete. Multiple previews and history comparisons can be slow. Unreadable scans may require a fresh import. Paper, Look, and Finish are a subset of NegPy. No dust repair UI, advanced masks, ICC monitor validation, or TIFF print export yet. Real Canon RAW scans still need testing.

Read safelight_desktop.py for the Qt app, safelight_engine.py for the processing bridge, and Install.command and Launcher.m for Mac setup. The original browser experiment (safelight.py and safelight_ui.html) is included for reference and is excluded from the installed app. The upstream README describes NegPy's own desktop app.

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
