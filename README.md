# exif-renamer

English | [繁體中文](README.zh-TW.md)

A safe, local command-line tool for macOS that renames photos and videos to
`YYYY-MM-DD_HHMMSS_NN.<ext>` from the capture time embedded in each file. It
renames folders in place, or consolidates several folders into one
destination, without ever overwriting a file.

```text
IMG_1234.HEIC  ->  2026-05-03_143025_00.heic
DSC00421.ARW   ->  2026-05-03_151002_00.arw
DSC00421.JPG   ->  2026-05-03_151002_00.jpg
```

## Features

- One naming scheme for iPhone, camera, and messaging-app media, sorted by
  capture time.
- Lowercase extensions, with `.jpeg` normalized to `.jpg`.
- RAW + JPG pairs and iPhone Live Photos (still + `.mov`) keep the same number.
- In-place mode for one or more folders, or consolidation into one destination
  with move (default) or copy.
- Exact duplicate skipping when consolidating (size, then SHA-256).
- `--dry-run` preview, a rename log for every real run, and re-runs that leave
  already-renamed files alone.

## Requirements

- macOS
- Python 3.13
- [uv](https://docs.astral.sh/uv/)
- [ExifTool](https://exiftool.org/), installed with Homebrew:

  ```sh
  brew install exiftool
  ```

  Without it, the tool stops with `exiftool was not found on PATH. Install it
  with: brew install exiftool`.

## Installation

Install the `exif-renamer` command from a clone of this repository:

```sh
uv tool install .
```

Or run it from the project without installing:

```sh
uv sync
uv run exif-renamer --help
```

## Usage

```text
exif-renamer [-h] [-o DEST] [--copy] [-r] [--dry-run]
             [--assume-video-local] [--fallback-mtime]
             directory [directory ...]
```

Always preview first with `--dry-run`; nothing on disk changes and no log is
written.

### Rename in place

Each folder is renamed in place, with its own `_NN` numbering:

```sh
exif-renamer ~/Pictures/trip --dry-run
exif-renamer ~/Pictures/trip ~/Pictures/party
exif-renamer ~/Pictures/2026 -r
```

### Consolidate into one folder

With `-o`, media from every source folder is moved into one destination,
sharing one `_NN` numbering with the files already there:

```sh
exif-renamer ~/Downloads/iphone /Volumes/SD/DCIM -r -o ~/Pictures/2026 --dry-run
exif-renamer ~/Downloads/iphone /Volumes/SD/DCIM -r -o ~/Pictures/2026 --copy
```

### Options

| Option | Description |
| --- | --- |
| `directory` | One or more source folders. |
| `-o`, `--output DEST` | Move every source's media into `DEST` (created on real runs). |
| `--copy` | Copy instead of move; requires `-o`. Sources stay untouched. |
| `-r`, `--recursive` | Also process every non-hidden subfolder. |
| `--dry-run` | Preview without changing anything. |
| `--assume-video-local` | Treat naive QuickTime video dates as local time instead of UTC. |
| `--fallback-mtime` | Use the file's modification time when capture metadata is missing. |

## How names are chosen

### Name format

`YYYY-MM-DD_HHMMSS_NN.<ext>`, for example `2026-05-03_143025_00.jpg`.

- `_NN` is always present and starts at `_00`. It only grows (`_01`, `_02`,
  and on to `_100` if ever needed) when different captures share the same
  second.
- Extensions are lowercased and `.jpeg` becomes `.jpg`; others keep their
  spelling (`.tif` stays `.tif`, `.tiff` stays `.tiff`).

### Capture time

The first valid tag wins:

- Photos: `EXIF:DateTimeOriginal`, `EXIF:CreateDate`, `XMP:DateTimeOriginal`.
- Videos: `Keys:CreationDate`, `QuickTime:CreationDate` (only with an explicit
  time zone), `EXIF:DateTimeOriginal`, `QuickTime:DateTimeOriginal`,
  `QuickTime:CreateDate`, `QuickTime:MediaCreateDate`,
  `QuickTime:TrackCreateDate`.

Empty, zero (`0000:00:00 00:00:00`), and invalid dates are ignored.

### Time zones

- A date with an offset such as `+08:00` keeps its recorded local time, so a
  trip abroad is named in that trip's local time.
- A date ending in `Z` (UTC) is converted to this Mac's time zone.
- Naive `QuickTime:CreateDate`, `MediaCreateDate`, and `TrackCreateDate`
  values in videos are read as UTC (what phones write) and converted to this
  Mac's time zone. Pass `--assume-video-local` for cameras that store local
  time there.
- Other naive dates (photo EXIF/XMP, `QuickTime:DateTimeOriginal`) are used
  as written.

Known limits: videos re-encoded by messaging apps carry the re-encode time,
not the original capture time; and UTC-only videos are always converted to
this Mac's current time zone.

### Missing metadata

A file with no usable capture date is skipped and listed as
`skipped (missing metadata)`. With `--fallback-mtime`, its filesystem
modification time is used instead (useful for EXIF-stripped LINE photos and
videos). File names are never parsed for dates.

### Pairs and numbering

- Files in the same folder with the same name stem (case-insensitive) are
  paired:
  - RAW + JPG (or any other formats) captured in the same second share one
    `_NN`.
  - A Live Photo still (`.heic`, `.heif`, `.jpg`, `.jpeg`) and its `.mov`
    pair when their Apple `ContentIdentifier` matches, or, with no conflicting
    identifier, when they are at most 3 seconds apart. The `.mov` takes the
    still's time and number.
- Files with the same stem whose extensions normalize to the same one (for
  example `IMG_0001.JPG` and `IMG_0001.jpeg`) get separate numbers.
- Different captures in the same second are ordered by sub-second time
  (`SubSecTimeOriginal`), then original file name, then relative path.
- Files that already have the correct name are left unchanged and keep their
  number, so running the tool again changes nothing.

## Consolidation mode

- All sources share one `_NN` numbering with the files already in `DEST`. Names
  already used in `DEST` are never taken.
- Other files already in `DEST` stay untouched, unless `DEST` is also given as
  a source; then its top-level files are renamed in place and the other
  sources are added to it.
- If `DEST` is inside a recursive source (`exif-renamer trip -r -o
  trip/merged`), it is not scanned as a source.
- The result is flat: subfolders are not recreated in `DEST`.

### Duplicates

When consolidating, files with exactly the same bytes as a file already in
`DEST`, or as another file in the same run, are skipped as
`skipped (duplicate): <path> (same as <kept file>)`.

- Files are compared by size first; SHA-256 is computed only when sizes match.
- The copy that is kept: a file already in `DEST`, then one with real capture
  metadata over a `--fallback-mtime` one, then the earlier capture time, then
  the relative path, then the absolute path.
- A duplicate takes no number and is never deleted; with move, it stays in its
  source folder.
- If one file of a pair is a duplicate, the remaining file keeps the pair's
  time and takes the kept copy's number when that name is free; otherwise it
  takes the next free number.

In-place mode never skips duplicates.

## Supported formats

- Photos: `.jpg`, `.jpeg`, `.heic`, `.heif`, `.png`, `.webp`, `.tif`, `.tiff`,
  `.dng`, `.cr2`, `.cr3`, `.arw`, `.nef`, `.raf`, `.orf`, `.rw2`, `.pef`,
  `.srw`
- Videos: `.mov`, `.mp4`, `.m4v`, `.3gp`, `.mts`, `.m2ts`, `.avi`, `.mkv`
- Sidecars: `.aae` and `.xmp` are never renamed. When a processed file has
  one in the same folder (same stem, or `<original name>.xmp`), it is listed
  as `sidecar not renamed: <sidecar> (media: <file>)`.

Other files are ignored and counted as `ignored`.

## Safety

- An existing file is never overwritten. Case-only and swapped renames go
  through a temporary name in the same folder.
- Moves across volumes and all copies are written to a temporary file in
  `DEST`, renamed into place, and only then is a moved source removed. A copy
  keeps the source's modification time.
- A fatal I/O error (disk full, quota exceeded, read-only volume) stops the
  run; the rest is reported as not attempted.
- Hidden files, AppleDouble `._*` files, and symbolic links are ignored, and
  hidden or symlinked folders are not entered.
- With `-r`, application libraries (such as `.photoslibrary`, `.aplibrary`,
  `.imovielibrary`, `.fcpbundle`) are not entered and are listed as
  `skipped (library)`. A source or `DEST` inside one is refused.
- Nothing is ever deleted: not duplicates, not skipped files, not emptied
  folders.
- Every source and the output path are checked before any file changes.

## Output and exit codes

Each change is printed as one line, labeled with its mode:

```text
[in-place, dry-run] /Users/you/Pictures/trip/IMG_0001.HEIC -> /Users/you/Pictures/trip/2026-05-03_143025_00.heic
[move] /Volumes/SD/DCIM/DSC00421.ARW -> /Users/you/Pictures/2026/2026-05-03_151002_00.arw
```

Skipped files, sidecar warnings, and a summary follow. In place:

```text
Summary: 2 renamed, 1 unchanged, 1 skipped (missing metadata), 3 ignored, 0 errors
```

When consolidating:

```text
Summary: 5 moved, 0 renamed, 0 unchanged, 1 skipped (missing metadata), 2 skipped (duplicate), 0 ignored, 0 errors
```

With `--dry-run`, counts read `would rename`, `would move`, or `would copy`.
Errors are printed to standard error, as `error: <path>: <message>` or, for a
failed rename or transfer, `error: <source> -> <target>: <message>`.

| Exit code | Meaning |
| --- | --- |
| `0` | Success, including dry runs and skipped files. |
| `1` | Any error: unreadable files or folders, a failed rename or transfer, a missing `exiftool`, or a rename log that cannot be written. |
| `2` | Invalid arguments: a source that is not a folder, `--copy` without `-o`, an output that is an existing file, or a path inside an application library. |

## Rename log

Every real run (never `--dry-run`) writes one CSV file to
`~/Library/Logs/exif-renamer/YYYYMMDD-HHMMSS.csv` and prints its path:

```text
operation,source,target
rename,/Users/you/Pictures/trip/IMG_0001.HEIC,/Users/you/Pictures/trip/2026-05-03_143025_00.heic
```

- `operation` is `rename`, `move`, or `copy`; paths are absolute.
- Only completed operations are recorded, each as it finishes, so a stopped
  run still lists everything that changed.
- If the log cannot be created, the run stops before touching any file.
- The log is a manual recovery record; there is no undo command.

## Development

| Task | Command |
| --- | --- |
| Sync environment | `uv sync` |
| Run the CLI | `uv run exif-renamer` |
| Run tests | `uv run pytest` |
| Build | `uv build` |
