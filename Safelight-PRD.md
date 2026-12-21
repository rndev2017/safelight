# Safelight · Product requirements

Working name · Draft 0.3 · 20 December 2026

## The job

After scanning a roll, I want to see every photograph as a usable positive, decide which compositions deserve a print, and spend my editing time on those frames. I want to learn darkroom printing as I work and revisit any decision later.

**First release outcome** — A photographer can go from a folder of Canon 90D negative scans to a printable contact sheet and a finished photograph without adjusting a slider during import or review.

The HTML prototype establishes the workflow and visual direction. Its simulated adjustments, sample images, file limits, browser storage, and current control layout are implementation shortcuts. Production processing must use NegPy. The name and detailed editor design are still open.

## Product decisions

- The roll is the unit of organization. The frame is the unit of selection, notes, and editing.
- Review precedes editing by default. The photographer can open any frame directly.
- Every frame has one review status — unreviewed, keeper, or rejected. A skipped frame stays unreviewed. Editing or exporting a frame leaves its review status alone.
- Preserve source scans, the initial positive, and the current print interpretation separately. A rejection never deletes a file or discards an edit.
- Keep the darkroom vocabulary. Teach it through visible comparisons, plain-language explanations, and progressively revealed controls.
- Adapt NegPy’s conversion, rendering, and editing capabilities. Reuse its existing roll, metadata, storage, and export behavior where it meets these requirements.

## Interface and processing boundary

Safelight owns navigation, defaults, guided review, decision history, and the presentation of print choices. NegPy owns negative conversion, color science, paper response, and final rendering. First verify which functions can be used independently of its UI. A thin interface is the goal. The integration method is still open.

Remove the everyday Roll tab from the proposed editor. Keep film setup in import and retain access to shared settings, calibration, and roll analysis under advanced roll information. The Analysis panel with curves, histogram, and zones is a separate optional diagnostic, collapsed by default.

## Required workflow

### 1 · All rolls

Show a cover image, title, film, camera, date when known, frame count, keepers, and outstanding review count. Let the photographer import a roll, open an existing one, update its details, and resume an interrupted review. A processing or partially failed roll must remain identifiable and accessible.

**Acceptance** — Close during review, reopen the archive, and return to the same roll and frame. Counts match the filters. A roll with zero keepers remains fully browsable.

### 2 · Import and roll information

Choose a folder of scans. Suggest camera and film from recognizable folder names. Display editable title, camera, lens, film stock, date shot, and roll notes. Unknown values can stay blank. Distinguish the film camera from the camera used to digitize the negative. Ask for the negative type when needed for reliable conversion.

Use NegPy to decode, crop, analyze the roll, and generate baseline positives automatically. Preserve frame order and original composition. Show processing progress. Identify unreadable frames by filename and allow a retry. Let the user correct a bad crop or orientation without first marking a keeper.

**Acceptance** — Import a folder named Yellowstone_Leica-M6_Kodak-Portra-400. The suggested film camera is Leica M6 even if scan metadata identifies a Canon 90D. Manual corrections survive reopening. A folder with an unfamiliar name can still be imported. One bad scan leaves the other frames available and its place in the sequence accounted for.

### 3 · Guided review and contact sheet

**Proposed default for testing** — Open new rolls in a distraction-free review of one positive at a time. Start with the first unreviewed frame. Show progress, frame number, keeper and reject counts. Keep or reject advances to the next undecided frame. Undo returns to the previous decision. Offer an optional note after rejection, including the last frame. Exiting to the full sheet is always available. Resume without redoing existing decisions.

After the last decision, show the complete marked sheet and counts. Allow changing decisions, printing or saving a sheet, and opening the keepers. No mandatory export. If there are no keepers, leave the sheet and review controls available. Test this route against going directly to the sheet.

**Proofing proposal** — Use NegPy Straight Proof as the initial reference, one print exposure and normal contrast across the roll. Test mixed-light rolls and difficult negatives. Allow a temporary lighter or darker inspection without changing the proof, edits, or exported sheet. Validate whether this rendering can be reused for individual previews. Keep a well-exposed scene from becoming the only useful part of the sheet by evaluating the fallback on real scans.

#### Contact sheet and loupe

Show the baseline positives in frame order. Offer All, Unreviewed, Keepers, and Rejected filters with live counts. Show frame numbers and preserve aspect ratios. Keep editing controls out of review. A larger loupe view supports the same decisions without covering the image.

| Action | Proposed shortcut | Result |
| --- | --- | --- |
| Navigate or skip | Arrow keys | Move without changing status |
| Keep | K | Trace the image edges in red grease pencil and advance |
| Reject | X | Draw a red X and advance immediately |
| Add a rejection note | N after X | Attach a note to the frame just rejected |
| Undo | Z | Reverse the last review decision |
| Toggle loupe | Space | Preserve the current frame |

Offer visible controls for the same actions. Never require a reason to reject. Allow adding, editing, and clearing a note later. Typing in a note must never trigger review shortcuts. Provide a clear way to restore a frame to unreviewed or switch its status directly.

**Acceptance** — Reject frame 06, advance to 07, and enter a note. Reopen the roll and verify that 06 owns the note. Edit 06 from Rejected, then make it a keeper. Its edit survives and the counts update. Moving the last frame out of a filter shows a useful empty state.

#### Quick orientation corrections

Rotate 90° left or right and flip horizontally or vertically during guided review, on the contact sheet, in the loupe, and in the darkroom. Use [ and ] for left and right rotation. On the sheet, select multiple frames or all frames in the active filter. Show the selected count. Apply actions only to those frames. Keep the current review position and decisions unchanged.

Render corrected orientation consistently in review, comparison tools, the filmstrip, contact sheets, and individual exports. Retain the untouched source and original proof. A corrected baseline uses current orientation with no creative print adjustments.

**Acceptance** — Select two frames in a filtered roll and rotate them together. Both get history entries. No other frame changes. Verify that portrait images retain their proportions and marks follow the actual image edges.

### 4 · Darkroom

“Edit keepers” opens only the selected frames. “Edit frame” works from any status. Display a clean photograph. Omit the filmstrip for one frame. For multiple frames, indicate the current frame through its number without grease marks or a second image outline.

Start with print exposure, contrast, and color balance when relevant. Offer a visual exposure test strip, an immediate baseline comparison, and a reset for the current frame. Use real NegPy rendering for each comparison. Explain the effect and direction of a control beside it. Hide color-only controls for monochrome work.

Required darkroom capabilities

| Tool | Interaction |
| --- | --- |
| Pick Better | Compare alternatives with the current print, keep a preference or skip, and refine with smaller changes. |
| Test Strip | Compare combinations of print exposure and contrast. |
| Ring-around | Choose among color balance variations around the current print. |
| Paper profiles | Compare the same negative on different papers and select a profile. Supply a sensible default. |
| Look | Give creative rendering controls a dedicated place after the basic print. |
| Finish | Provide access to local corrections, dust repair, and finishing controls before output. |

Retain the ability to dodge and burn. Confirm the mapping to the installed NegPy version. Comparison tools use the same starting render and only change the chosen frame. Cancel must leave the previous print intact.

**Prototype scope** — The HTML demo uses existing positives with simulated print adjustments. Guided review, Pick Better, Test Strip, and Ring-around are interactive. Straight Proof rendering, paper simulation, full Look and Finish, and actual negative conversion require integration.

**Acceptance** — Adjust one keeper and compare it with its original positive. Return to the sheet and verify that its baseline and neighboring frames are unchanged. Reopen the edit and export it. Compare against the same NegPy settings under the same color-management conditions.

#### Version history and before/after

- Start every frame with a protected original proof. Record the full rendering state for each committed image edit, including orientation, a descriptive action, and time. Group a continuous slider drag into one entry. Record an accepted visual comparison as one edit. Exclude transient previews and cancelled comparisons.
- Keep review flags, notes, and roll metadata independent of print versions. Restoring an edit must leave these unchanged.
- Allow an instant comparison of the current print against the orientation-corrected baseline. In History, allow any two saved versions side by side, including the original orientation. Show their version numbers, action names, and available timestamps.
- Restoring either side appends a version without deleting later work. Save each batch adjustment in each affected frame’s history. Persist history across sessions. An existing edit without prior history is a single starting edit.
- Production versions must include relevant NegPy settings, paper, masks, local adjustments, and rendering context needed to reproduce the print.

**Acceptance** — Rotate a frame, adjust exposure and contrast, compare V1 against V2, restore V1, and reopen. Confirm V3 remains available and V4 reproduces V1. Verify the contact sheet retains its proof tones and the finished export uses V4.

### 5 · Export and print

Treat the contact sheet and finished photograph as separate outputs.

| Output | Source | Choices |
| --- | --- | --- |
| Contact sheet | Baseline positives in frame order | Entire roll or keepers only, independently switch grease marks on or off, preview and print or save PDF |
| Finished photograph | Current edited render | Export an individual image at intended output resolution with no review marks or notes |

Include roll identification and frame numbers on sheets. Reject notes stay private. Changing export settings must leave review decisions untouched. Show an explicit warning if a full-roll export would omit a failed frame.

**Acceptance** — Export the entire roll twice. The marked version has red keeper borders and rejection Xs. The clean version contains exactly the same frames and numbering. A keepers-only sheet preserves the original numbers. Verify page breaks and margins on a physical print or PDF.

## Quality and validation

- Work locally and preserve original files. Persist roll metadata, frame order, decisions, notes, baseline references, edits, and review position across restarts.
- Use a separate test library during development until compatibility with existing NegPy data is verified. Never silently migrate or overwrite an existing library.
- Validate with a real color roll and a grainy black-and-white roll, including portrait frames and difficult exposures. Check a full 36-frame sheet and an archive of roughly 34 rolls.
- Measure time to first usable preview, complete contact sheet, and navigation latency on the target Mac. Set performance budgets after measuring NegPy on the same scans.
- Review typography, spacing, focus indicators, slider precision, keyboard use, and image scale on the 27-inch ProArt display and a smaller laptop screen. The HTML control layout still needs refinement.

## Proposed defaults for review

| Decision | Starting point |
| --- | --- |
| Platform | Local macOS desktop application, built on NegPy |
| Baseline | Trial Straight Proof with temporary inspection adjustments. Compare against individual frame metering. |
| Existing archive | Start with new imports. Verify existing NegPy edits can be read safely before offering migration. |
| Rejection history | Retain notes privately after a status change until the user clears them. |
| Output presets | US Letter contact sheet, full-resolution JPEG and 16-bit TIFF for individual prints |
| First milestone | Prove one real roll from import to marked and clean contact sheets, then one keeper through NegPy editing and export. |

## Deferred

Evaluate ML dust detection against NegPy’s optical removal on actual scans, including grain and fine detail. Cross-roll book sequencing, project management, and printer-specific layouts can follow. Automated aesthetic ranking is outside the core workflow.

## Questions before implementation

1. Must the first release resume existing NegPy rolls and edits, or can it start with newly imported folders?
2. Should guided review open automatically on import, or should the sheet open first?
3. When baseline processing needs correction, should the original proof remain available as a separate version?

Before committing to the architecture, inspect the installed NegPy version, confirm its storage and processing interfaces, and compare one real baseline and finished render with the unmodified application.
