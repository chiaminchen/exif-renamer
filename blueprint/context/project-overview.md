# exif-renamer - Project Overview

<!-- blueprint:source-hash 1f278217b82fee9152920d42e0ebe97e2f9b1efec8adcc9c4a369ace3e5a5d4f -->

> A safe, local Python CLI that renames photos and videos to
> `YYYY-MM-DD_HHMMSS_NN.<ext>` from their embedded capture time, in place or
> consolidated into one destination folder.

## Problem

Media from iPhones, DSLR/mirrorless cameras, and messaging apps (such as LINE)
use device-specific names (`IMG_1234.HEIC`, `DSC00421.ARW`) and inconsistent
extension casing. Chronological browsing across devices is hard, and merging
folders risks name collisions and overwrites. `exif-renamer` produces one
uniform, collision-free naming scheme while keeping paired files (RAW + JPG,
Live Photo still + `.mov`) aligned.

## Users

- **Primary (only MVP user):** the author, on macOS, organizing local folders
  of mixed iPhone, camera, and LINE media from the terminal.
- **Possible later:** family members without terminal experience, served by a
  future native macOS (SwiftUI) GUI. Not in MVP.

## Usage model

- Local, single-user CLI on trusted personal media directories, including
  external volumes (SD cards, SSDs).
- **Data-integrity boundary (mandatory invariants):** never overwrite;
  two-phase renames for APFS case-only and swap/chain collisions; cross-device
  transfers via temp file in `<dest>`, atomic rename, source unlinked only after
  success; skip symlinks; never auto-delete duplicates or source folders; skip
  files without valid capture metadata unless `--fallback-mtime`; every real run
  leaves a rename log of completed operations.
- **Non-requirements:** no authentication, network calls, multi-tenancy, or
  remote APIs.

## Features

Build-plan order. Headline: the rename planner (3) plus the safe executor (4),
which together deliver the first end-to-end CLI slice.

### Milestone 1 - Core metadata reading and safe single-folder renaming

1. **pytest test harness** - `pytest` via uv with an example test, so every
   logic step has an automated gate.
2. **ExifTool metadata reader and capture timestamp resolver** - verify
   `exiftool` on `PATH`, batch-read metadata through `-@ -` stdin argfiles
   (chunked), apply tag priority and timezone rules, flag missing timestamps,
   opt-in `--fallback-mtime`.
3. **Pairing, collision sequencing, and idempotent rename planner** - compute
   targets, Option A stem pairing (RAW + JPG, Live Photo), same-stem extension
   collisions, deterministic `_NN` ordering, slot reservation for
   already-formatted files.
4. **Safe rename executor and CLI end-to-end flow** - wire the CLI, two-phase
   in-place renames, `--dry-run`, per-run rename log CSV, sidecar warnings, and
   summaries.

### Milestone 2 - Recursive scanning, multi-folder consolidation, packaging

5. **Recursive mode and filesystem hardening** - `-r`, per-directory `_NN`
   scope, skip hidden/`._*`/symlinks, reliable exit codes on partial errors.
6. **Multi-folder input, consolidation, and duplicate detection** - split into:
   - **6a. Multi-folder in-place input and preflight validation** - several
     sources, per-directory `_NN`, `Path.resolve()` dedup (nested dirs under
     `-r`), every source validated before any change.
   - **6b. Consolidation mode with move/copy and cross-device transfers** -
     `-o <dest>` (move default, `--copy`), one global `_NN` space, overlap
     handling, never-overwrite transfers (temp file + `shutil.copy2`, source
     unlinked only after success, halt on fatal I/O), `move`/`copy` log rows.
   - **6c. Consolidation duplicate detection** - size-then-SHA-256 index of
     `<dest>` and sources, duplicate precedence, `skipped (duplicate)` with no
     slot, surviving paired sibling reuses the duplicate's `_NN` when free.
7. **Documentation and packaging polish** - complete `README.md` and
   `pyproject.toml` metadata for `uv build` and `uv tool install .`.

## Domain rules

### Naming

- Target: `YYYY-MM-DD_HHMMSS_NN.<ext>`, `_NN` always present, starting `_00`,
  growing to 3+ digits if needed. Extensions lowercase; `.jpeg` -> `.jpg`;
  others keep their spelling (`.tif` stays `.tif`).
- Already formatted: matches `^\d{4}-\d{2}-\d{2}_\d{6}_\d{2,}\.[a-z0-9]+$`, its
  prefix equals the resolved capture time, and its extension is already
  normalized. Such files stay unchanged and reserve their `_NN` slot.

### Supported extensions

- Photos: `.jpg .jpeg .heic .heif .png .webp .tif .tiff .dng .cr2 .cr3 .arw
  .nef .raf .orf .rw2 .pef .srw`
- Videos: `.mov .mp4 .m4v .3gp .mts .m2ts .avi .mkv`
- Sidecars (detected for warnings only, never touched): `.aae`, `.xmp`

### Timestamp resolution

- Photos: `EXIF:DateTimeOriginal` -> `EXIF:CreateDate` ->
  `XMP:DateTimeOriginal`.
- Videos: `Keys:CreationDate` -> `QuickTime:CreationDate` (with explicit
  offset) -> `EXIF:DateTimeOriginal` / `QuickTime:DateTimeOriginal` ->
  `QuickTime:CreateDate` -> `QuickTime:MediaCreateDate` ->
  `QuickTime:TrackCreateDate`.
- Reject invalid or zero timestamps (`0000:00:00 00:00:00`).
- Explicit offset: keep the recorded local wall-clock time. `Z`: convert to the
  machine's local timezone.
- Naive `QuickTime:CreateDate`, `MediaCreateDate`, `TrackCreateDate` on
  videos: UTC by default, converted to local time; `--assume-video-local`
  keeps their wall-clock time instead (cameras storing local time). Basis:
  1,616 of 1,636 such real videos were phone recordings storing UTC.
- Other naive values (photo EXIF/XMP, `QuickTime:DateTimeOriginal`,
  `EXIF:DateTimeOriginal` in videos): wall-clock as-is under either flag.
- Known limits: messaging-app re-encodes (such as 540x960 iOS re-encodes)
  carry the re-encode time, not capture time; UTC-only videos convert to the
  machine's timezone (no `--timezone` override in MVP).
- Missing metadata: `skipped (missing metadata)` by default; with
  `--fallback-mtime`, use filesystem `mtime` directly (no filename parsing).
- Live Photo tags read: `Apple:`, `QuickTime:`, `Keys:ContentIdentifier`.

### Pairing and ordering

- Pairing only within the same source directory, same stem (case-insensitive).
- RAW + JPG: same stem and same capture second share one `_NN`.
- Live Photo: still (`.heic .heif .jpg .jpeg`) + `.mov` pair on matching
  `ContentIdentifier`, or with no conflicting identifier and timestamps within
  3 seconds. The `.mov` inherits the still's timestamp and slot.
- Same stem with colliding normalized extension and different content splits
  into separate slots (`_00.jpg`, `_01.jpg`).
- Same-second ordering: sub-second EXIF (`SubSecTimeOriginal`) -> original
  filename -> canonical relative source path.

### Modes

- **In-place (default):** each source directory renamed in place, `_NN` scoped
  per directory; every valid file is renamed (no duplicate skipping).
- **Consolidation (`-o <dest>`):** flatten all sources into `<dest>` (created on
  real runs) with one global `_NN` space including existing formatted files in
  `<dest>`. Move by default, `--copy` optional. Unformatted files already in
  `<dest>` stay untouched unless `<dest>` is also a source.
- **Duplicates (consolidation only):** index `<dest>` and sources by byte size,
  SHA-256 only on size matches. Precedence: existing `<dest>` file, then real
  metadata over `--fallback-mtime`, then earlier timestamp, then relative path.
  Skip as `skipped (duplicate)`, never delete, allocate no slot. A surviving
  paired sibling may reuse the duplicate's `_NN` when that extension is free in
  `<dest>`, otherwise it takes the next free slot.
- **Preflight:** sources exist and are directories; `--output` is not an
  existing non-directory; `--copy` requires `-o`. Sources deduplicated via
  `Path.resolve()`, including nested dirs under `-r`.
- **Overlap:** `<dest>` inside a recursive source is excluded from scanning
  (reservations only). `<dest>` equal to a source: its top level is processed
  in place and other sources consolidate into it.

### Rename log and sidecars

- Real runs only: one CSV per run at
  `~/Library/Logs/exif-renamer/YYYYMMDD-HHMMSS.csv`, columns `operation`
  (rename / move / copy), `source`, `target` (absolute paths). Directory created
  on demand; if the log cannot be written before the first operation, abort
  non-zero. Rows appended as each operation succeeds.
- Sidecars matching a processed file's stem (case-insensitive) or
  `<original filename>.xmp` in the same directory are listed under "sidecars
  not renamed". Read-only; no effect on pairing, slots, duplicates, or exit
  code.

## Data model

No database or remote storage. All models below are in-memory, derived from
the plans; names are suggestions for the first feature specs to lock.

### MediaFile

- `path` (Path) - absolute source path
- `source_root` (Path) - the resolved source directory it was scanned from
- `relative_path` (str) - path relative to `source_root`, for tie-breaking
- `stem` (str), `original_ext` (str), `target_ext` (str, normalized)
- `kind` (`photo` | `video`)
- `capture_time` (naive local `datetime` | None)
- `time_source` (`metadata` | `mtime` | None)
- `subsec` (str | None) - from `SubSecTimeOriginal`
- `content_identifier` (str | None) - Apple Live Photo id
- `size` (int, bytes); `sha256` (str | None, computed lazily on size match)
- `is_formatted` (bool) - already matches target and keeps its slot

### CaptureGroup

- `members` (list[MediaFile]) - one file, or a paired set sharing one slot
- `capture_time` (datetime) - shared second; Live Photo `.mov` inherits
- `sort_key` (tuple) - subsec, original filename, relative path
- `seq` (int) - assigned `_NN`
- Belongs to one directory scope (in-place) or the global `<dest>` scope

### PlannedOperation

- `operation` (`rename` | `move` | `copy` | `unchanged`)
- `source` (Path), `target` (Path)
- Executed via two-phase rename or temp-file transfer as required

### SkippedFile

- `path` (Path)
- `reason` (`missing metadata` | `duplicate` | `ignored` | `error`)

### SidecarWarning

- `sidecar` (Path), `media` (Path) - the media file it was associated with

### RenameLogRow (CSV)

- `operation`, `source`, `target` - one row per completed operation

### RunSummary

- counts: processed (renamed / moved / copied), unchanged, skipped (missing
  metadata), skipped (duplicate), ignored, errors
- lists: skipped files with reason, errors, sidecar warnings, log path
- exit code

> Lock `MediaFile`, `CaptureGroup`, and `PlannedOperation` in features 2 and 3;
> the executor (4) and consolidation (6) depend on them. Keep planning and
> execution independent of the CLI layer so a later GUI can reuse them.

## Tech stack

- **Python 3.13** (`.python-version`), standard library only at runtime
  (`argparse`, `pathlib`, `subprocess`, `json`, `datetime`, `re`,
  `dataclasses`, `shutil`, `hashlib`, `errno`).
- **uv** with the `uv_build` backend; never pip or system Python.
- **exiftool** (external, `brew install exiftool`), batch JSON via `-@ -` stdin
  argfiles; missing binary exits cleanly with an install hint.
- **pytest** (dev) via `uv run pytest`, with mocked exiftool payloads and
  temporary directories.

## Monetization

Not applicable. Personal utility.

## UI/UX

CLI only.

- `exif-renamer <dir> [<dir> ...]` - in-place rename
- `exif-renamer <dir> [<dir> ...] -o <dest>` - consolidate
- Options: `-r/--recursive`, `-o/--output <dest>`, `--copy` (requires `-o`),
  `--dry-run`, `--assume-video-local`, `--fallback-mtime`
- Output: `old_path -> new_path` per operation labeled with mode (and dry-run);
  summary counts; skipped files with reasons; errors; sidecar warnings; rename
  log path on real runs.
- Exit codes: `0` on success, including dry-run and clean skips; non-zero on
  invalid arguments, missing or invalid paths, missing `exiftool`, log write
  failure, or rename/transfer failures.

## Deployment

- Local package: `uv run exif-renamer` in development; `uv build` or
  `uv tool install .` to install.
- Private GitHub repository `exif-renamer`.
- No hosting, servers, workers, env vars, or secrets.

## Non-goals (MVP)

Date-based subfolders, writing metadata, renaming sidecars, auto-deleting
duplicates or folders, perceptual near-duplicate detection, filename date
parsing, GUI/web/daemon, automated undo. Post-MVP candidates: SwiftUI GUI,
undo from logs, sidecar renaming, `--timezone`, near-duplicate review,
filename date parsing, date-based folders.

## Open questions

- `build-plan.md` item 2 still names `--assume-video-utc`; it is kept as the
  record of what was built and is superseded by `project-plan.md`
  (`--assume-video-local`, UTC default).
- Duplicate slot reuse: `project-plan.md` §3 rule 5 covers only a duplicate of
  an existing formatted `<dest>` file. Feature 6c, by the user's decision, also
  reuses the slot of a planned keeper (another source batch, or a
  `<dest>`-as-source file being renamed), and adds absolute path as the final
  precedence tie-break. The plan text has not been updated to match.
- The rename log records completed operations only. A crash between the two
  phases of a two-phase rename can leave a temporary name that the log does not
  show; the plans do not say how it is reported or recovered.
- Milestone 1 is titled "single-folder", while the CLI contract accepts
  multiple directories; multi-folder input landed in feature 6a.
