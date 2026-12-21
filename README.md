# Safelight for Mac

Safelight turns a folder of scanned film negatives into a contact sheet. Review the roll, mark the frames you want to print and export full-size JPEGs.

**Beta 0.1** · Apple silicon · Color and black-and-white negatives

## Install

1. On GitHub, choose **Code → Download ZIP**. Unzip the folder on your Mac.
2. Double-click **Install.command**. Keep Terminal open while the installer builds the app.
3. If macOS asks for the Command Line Tools, install them and open **Install.command** again.
4. Open **Safelight** in the Applications folder inside your home folder.

The installer needs internet access and several GB of free space. It downloads build tools and compiles the app on your Mac. Apple has not notarized this build. Intel Macs remain untested.

Read the [installation guide](START-HERE.md#installation) for the Terminal command and log locations.

## Try a roll

Start with copies of a few consecutive TIFF or CR3 scans from one roll. Real Canon RAW scans still need testing.

1. Choose **Import Roll…**, select the folder and choose **Color** or **B&W**.
2. Click **Prepare Proofs**. In **Guided Review**, press **K** to keep a frame or **X** to reject it.
3. Open **Print Sheet…** to print a contact sheet or save a PDF. Choose **Edit Keepers** to adjust individual photos and save JPEGs.

[First roll guide](START-HERE.md#first-roll) · [Report a problem](START-HERE.md#report-a-problem) · [Beta limitations](START-HERE.md#scope-and-source)

<details>
<summary>Preview the contact sheet design</summary>

![Contact sheet design with the Rejected filter selected](docs/design/previews/contact-sheet-v2.png)

</details>

## Your photos

Safelight links to the original scans. Keep them in place for editing and export. Back up the scans and `~/Library/Application Support/Safelight/rolls`.

Feedback stays on your Mac. Check screenshots and logs for private photos, notes and file paths before you share them.

## Development

See [Contributing](CONTRIBUTING.md) for setup and tests. The [design archive](docs/design/README.md) includes proposals that may differ from the app.

## Credits and license

Safelight uses [NegPy 0.71.1](https://github.com/marcinz606/NegPy/tree/95003af8f82a1f9e2fc284b3456f0b4cbff2e667) for film processing. The [NegPy README](README.negpy.md) describes the separate upstream app.

Safelight and NegPy use the [GNU GPL v3](LICENSE). See the [third-party notices](NOTICE.md) and the [Newsreader font license](Newsreader-OFL.txt).
