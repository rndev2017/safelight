# Safelight design archive

Open a local HTML file to try a design. The previews use the bundled Newsreader font. They do not save reports or change your library.

## [Safelight design system](design-system.html)

Use the design system for new Safelight screens. It collects the colors, type styles and controls from the Mac app. The versioned studies below show how each screen fits together.

## [Guided review · Version 1](review-v1.html)

Use **K** to keep a frame or **X** to reject it. Press **N** to add a note to the frame you just rejected. Press **Z** to undo a decision. The last decision opens the contact sheet.

Use the arrow keys to browse. Press **Space** to enlarge the proof. Open the three-dot menu to [preview the white editing surround](review-v1.html#edit). The proof stays the same.

![One proof with the roll title and a single row of controls](previews/review-v1.png)

## [Contact sheet · Version 1](contact-sheet-v1.html)

The sheet opens with a sample roll of 37 frames. Filter the sheet or use **Hide Marks** to inspect the images. Open a frame to change its mark. Use **Select** to turn several frames together. Choose **Guided Review** from the three-dot menu to continue with the same roll.

![Contact sheet with hand-drawn keeper outlines and rejection marks](previews/contact-sheet-v1.png)

Both studies use crops of the [bundled sample](../media/0680.webp). For a different roll, choose **Try Local Photos…** and select JPEG, PNG or WebP previews. Images and decisions stay in the tab until you reload it or replace the roll. The studies do not process negatives.

## [App icon padding · Version 1](icon-padding-v1.html)

Compare three enlargers on the same tile. Switch backgrounds and try each Dock size. The Mac app uses option B at 90% of the original artwork size. Option C uses 80%.

![Three enlargers with different spacing](previews/icon-padding-v1.png)

## [Import and archive · Version 2](import-v2.html)

The batch preview uses three sample folders. Select a roll to check its details. Choose Color or B&W for each roll. **Remove from Batch** leaves a folder out of this import.

![Batch review with two film choices](previews/import-v2.png)

Select **Prepare Proofs**. Each folder gets a separate card. Try **Import Roll…** during processing to add another roll. Select **Import Subfolders…** to see another sample batch. The mockup uses an illustration and simulates progress.

![One roll processing and two waiting](previews/import-v2-queue.png)

## [Import dropdown spacing · Version 1](dropdown-v1.html)

Select **Show original spacing** to compare the same four results for `tm`. The search results use the same padding as the dropdown menu.

![Film stock suggestions on macOS](previews/dropdown-v1-mac.png)

## [Import and archive · Version 1](import-v1.html)

Compare [A, the simple form](import-v1.html#a), with [B, the film label](import-v1.html#b). Type a name in Film stock, Camera or Lens. Use the arrow keys and Return to select a match. The offline lists in `gear-v1.js` come from the bundled NegPy catalogs in `gear/`. Slide is a preview only.

![Simple roll form](previews/import-v1-a.png)

The Mac app uses the simple form. Compare the [Color capture](previews/import-v1-mac-color.png) and [B&W capture](previews/import-v1-mac-bw.png) with the preview. The second capture shows automatic edge detection off.

![Roll form with a film label](previews/import-v1-b.png)

Select **Prepare Proofs** for a simulated import. The [new card](import-v1.html#progress) shows the first proof and the number of completed proofs. The coast is an illustration.

![Progress on the new roll](previews/import-v1-progress.png)

Open [Archive](import-v1.html#ready). Select **Unload…** and confirm. Select **Restore Point Lobos** to bring back the sample roll.

Open [Feedback](import-v1.html#history) for sample reports. Use **New Feedback…** to mark the example screenshot. Reload the page to clear the demo.

![Feedback with a marked screenshot](previews/import-v1-history.png)

## [Version 2 · Enlarger and floating feedback](archive-v2.html)

The graphite enlarger projects warm white light onto the paper. The wordmark opens the archive.

![Archive with a floating Feedback button](previews/archive-v2.png)

Click the speech bubble or press **⌥⌘F**. Draw on the preview, undo a mark and type a note. Save simulates a local report in `feedback.json`.

Select **App icon** to compare sizes. Small icons simplify the lamp and lens.

![Enlarger at five icon sizes](previews/icon-v2.png)

## [Version 1 · Two archive layouts](archive.html)

Choose **A** for the enlarger or **B** for the contact sheet.

![First enlarger design](previews/archive-v1.png)

![Contact sheet design](previews/sheet-v1.png)

## References

The layouts pair the first action with a short explanation. See [Carbon’s empty state patterns](https://carbondesignsystem.com/patterns/empty-states-pattern/) and [Apple’s ContentUnavailableView](https://developer.apple.com/documentation/swiftui/contentunavailableview).

The [Beseler 23C manual](https://www.jollinger.com/photo/cam-coll/manuals/enlargers/beseler/Beseler_23C%28older%29.pdf) shows the column, bellows and lens above the baseboard.
