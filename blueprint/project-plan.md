# Project Plan

> User-owned product plan for `exif-renamer`. Developed through `/discovery`
> and ready to edit directly at any time. Run `/overview` when finalized to
> generate `blueprint/context/project-overview.md`.

## 1. Problem - What problem are we solving?

Photos and videos exported from different devices (such as iPhone `HEIC`/`MOV`
files and DSLR/mirrorless `RAW` + `JPG` or `MP4` files) use inconsistent,
device-specific filenames (`IMG_1234.HEIC`, `DSC00421.ARW`, `MVI_0089.MOV`) and
inconsistent extension casing (`.JPG` vs `.jpg`, `.JPEG` vs `.jpg`). This makes
chronological browsing across devices difficult, risks filename collisions when
combining multiple folders, and breaks clean sorting.

`exif-renamer` solves this with a safe, local Python CLI that renames photos
and videos based on their embedded capture date and time, producing a uniform
`YYYY-MM-DD_HHMMSS_NN.<ext>` filename format with lowercase extensions
(`.jpeg`/`.JPEG` normalized to `.jpg`). It supports both in-place renaming
across one or more folders and safely consolidating multiple folders into a
single destination directory without filename collisions or accidental
overwrites, while keeping paired files aligned.

## 2. Users - Who is this for?

Primary user: an individual photographer or developer on macOS who organizes
one or more local folders containing mixed iPhone photos/videos, DSLR/mirrorless
camera files, and messaging-app downloads (such as LINE) from the terminal.

## 3. Features - What does the MVP need?

### Core MVP capabilities

- **Uniform timestamp renaming**: Rename supported photos and videos to
  `YYYY-MM-DD_HHMMSS_NN.<ext>` (for example, `2026-05-03_143025_00.jpg`), with
  file extensions normalized to lowercase and `.jpeg`/`.JPEG` canonicalized to
  `.jpg`.
- **Broad photo and video format support**: Cover common photos and videos with
  first-class support for iPhone `HEIC`/`MOV` and DSLR/mirrorless `RAW` formats:
  - Photos: `.jpg`, `.jpeg`, `.heic`, `.heif`, `.png`, `.webp`, `.tif`, `.tiff`,
    `.dng`, `.cr2`, `.cr3`, `.arw`, `.nef`, `.raf`, `.orf`, `.rw2`, `.pef`,
    `.srw`
  - Videos: `.mov`, `.mp4`, `.m4v`, `.3gp`, `.mts`, `.m2ts`, `.avi`, `.mkv`
- **Stem-based pairing, Live Photo alignment, and collision sequencing (Option A)**:
  - Keep paired files that share the same original filename stem within the
    same source directory (for example, DSLR `RAW` + `JPG` such as
    `DSC0100.ARW` + `DSC0100.JPG`, or iPhone Live Photo `IMG_0001.HEIC` +
    `IMG_0001.MOV`) on the same `_NN` sequence number.
  - Keep iPhone Live Photo `.mov` clips aligned with their companion still
    photo even when the `.mov` starts 1 to 2 seconds earlier, using Apple
    `ContentIdentifier` metadata or a 3-second tolerance.
  - Always include the zero-padded sequence suffix starting at `_00`,
    incrementing to `_01`, `_02`, and beyond only when distinct captures collide
    in the same second (expanding naturally to 3+ digits such as `_100` if ever
    needed).
- **Accurate photo and video timestamp resolution**:
  - Extract metadata in batch via local `exiftool` using `-@ -` stdin argfiles,
    prioritizing timezone-aware Apple `Keys:CreationDate` for iPhone `MOV` files
    so videos align with co-captured `HEIC` photos, and reading Apple
    `ContentIdentifier` tags for Live Photo pairing.
  - Handle video timezone nuances explicitly: naive QuickTime timestamp tags
    are read as UTC by default (the QuickTime convention, and what phones
    write), with `--assume-video-local` for cameras that store local time in
    them.
- **Directory scope control and multi-folder consolidation**:
  - Accept one or more source directories (`<directory> [<directory> ...]`).
  - Scan only the top level of each source directory by default; support
    `-r` / `--recursive` to process non-hidden subdirectories.
  - **In-place mode (default, no `-o` / `--output`)**: Rename each directory in
    place with collision sequence numbers (`_NN`) scoped independently per
    directory.
  - **Consolidation mode (`-o` / `--output <dest>`)**: Flatten and consolidate
    supported media from all source directories (and subdirectories when `-r`
    is set) into a single destination directory `<dest>` with unified `_NN`
    collision avoidance across all sources and existing formatted files in
    `<dest>`. Default operation is **move**; pass `--copy` to copy instead and
    leave source files intact. Automatically create `<dest>` on real runs if it
    does not exist.
- **Preview, deduplication, and safe execution**:
  - Support `--dry-run` to preview planned renames, moves, copies, directory
    creation, and skipped files without modifying disk.
  - Never overwrite existing files.
  - Maintain idempotency on re-runs: already-formatted files stay untouched and
    reserve their `_NN` slots; in consolidation mode (`-o <dest>`), detect exact
    byte-for-byte duplicates across `<dest>` and the current source batch by
    comparing exact file size (bytes) first and computing SHA-256 only on size
    matches, skipping duplicates safely without deleting source files (catching
    repeated `--copy` runs, overlapping backups, and identical messaging-app
    downloads even when saved on different days with different `mtime`).
  - Skip files missing valid capture metadata by default and list them in the
    summary report instead of guessing from filesystem `mtime`. Provide an
    explicit opt-in `--fallback-mtime` flag (off by default) to fall back to
    the file's local filesystem `mtime` when organizing EXIF-stripped files
    such as LINE photos and videos.
  - Write a rename log for every real run (never for `--dry-run`): one CSV file
    per run in `~/Library/Logs/exif-renamer/` named
    `YYYYMMDD-HHMMSS.csv`, with columns `operation` (rename / move / copy),
    `source` (absolute path), and `target` (absolute path), recording only
    operations that succeeded. The log path is printed in the summary. The log
    is a manual recovery record; an automated undo command is deferred.
  - Warn about orphaned sidecar files: when a renamed, moved, or copied media
    file has a sidecar in the same source directory (`.aae` or `.xmp` sharing
    its stem case-insensitively, or `<original filename>.xmp`), list the
    sidecar in a "sidecars not renamed" warning section. Sidecars are never
    renamed, moved, or deleted in MVP, and warnings do not change the exit code.

### Detailed business rules and edge cases

1. **Metadata field priority and `--fallback-mtime`**
   - **Photos**: `EXIF:DateTimeOriginal` -> `EXIF:CreateDate` ->
     `XMP:DateTimeOriginal`.
   - **Videos**: `Keys:CreationDate` -> `QuickTime:CreationDate` (when carrying
     an explicit timezone offset) -> `EXIF:DateTimeOriginal` /
     `QuickTime:DateTimeOriginal` -> `QuickTime:CreateDate` ->
     `QuickTime:MediaCreateDate` -> `QuickTime:TrackCreateDate`.
   - **Live Photo pairing tags**: Read `Apple:ContentIdentifier`,
     `QuickTime:ContentIdentifier`, and `Keys:ContentIdentifier` alongside
     timestamps.
   - Reject invalid or zero timestamps (for example `0000:00:00 00:00:00`).
   - **Missing capture metadata**: Skip the file by default (`skipped (missing
     metadata)`). Only when `--fallback-mtime` is explicitly passed, fall back
     directly to the file's local filesystem `mtime` (without heuristic
     filename regex parsing, keeping behavior predictable).

2. **Timezone handling**
   - **Explicit numeric offset** (for example `2026:05:03 14:30:25+08:00`): use
     the recorded local wall-clock date and time in that offset, preserving the
     local capture time (including during travel) and aligning iPhone `MOV` with
     `HEIC`.
   - **Explicit `Z` (UTC)**: convert to the machine's current local timezone.
   - **Naive QuickTime video tags** (`QuickTime:CreateDate`,
     `MediaCreateDate`, `TrackCreateDate`): interpret as UTC and convert to
     local time by default. When `--assume-video-local` is passed, preserve
     their wall-clock time as-is instead (for cameras that store local time in
     these tags).
   - **Other naive timestamps** (photo EXIF/XMP tags,
     `QuickTime:DateTimeOriginal`, `EXIF:DateTimeOriginal` in videos):
     preserve wall-clock time as-is, unaffected by either flag.
   - Rationale (checked on 2026-12-06 against 15,813 of the author's real
     files): 1,616 of 1,636 videos whose capture time came from a naive
     QuickTime tag were phone recordings storing UTC, off by exactly 8 hours
     under the previous wall-clock default. No camera `MP4` was present.
   - Accepted limitation: videos re-encoded by messaging apps (for example
     540x960 iOS re-encodes) carry the re-encode time in naive QuickTime
     tags, not the original capture time; neither the UTC default nor
     `--assume-video-local` can recover it.
   - Accepted MVP limitation: UTC-only videos recorded in a different travel
     timezone convert to the machine's local timezone; an explicit `--timezone`
     override is deferred as a post-MVP enhancement.

3. **Pairing, Live Photo alignment, and extension collisions**
   - Pairing is strictly scoped to files within the **same source directory**
     sharing the same original filename stem (case-insensitive on APFS), so
     unrelated files with matching names across different folders (such as
     `cameraA/IMG_0001.JPG` and `cameraB/IMG_0001.MOV`) are never paired.
   - **DSLR `RAW` + `JPG` pairing**: Same-stem files in the same source
     directory that resolve to the same capture second share one `_NN` slot.
   - **iPhone Live Photo pairing**: Within the same source directory, a
     same-stem still photo (`.heic`, `.heif`, `.jpg`, `.jpeg`) and `.mov` pair
     when either (a) both carry matching Apple `ContentIdentifier` values, or
     (b) neither carries a conflicting `ContentIdentifier` and their resolved
     capture timestamps are within 3 seconds of each other. When paired, the
     `.mov` inherits the still photo's resolved capture timestamp and shares its
     `_NN` slot.
   - **Colliding normalized extensions**: Files with the same stem whose
     normalized target extension collides (for example `IMG_0001.JPG` and
     `IMG_0001.jpeg`, which both normalize to `.jpg`) cannot occupy the same
     `_NN` slot. If their content differs, split them deterministically into
     separate slots (`_00.jpg`, `_01.jpg`).

4. **Deterministic ordering within a second**
   - When multiple non-paired captures occur within the same second, sort groups
     deterministically by:
     1. Sub-second EXIF data (such as `SubSecTimeOriginal`) when available,
     2. Original filename ascending,
     3. Canonical relative source path ascending (breaks ties reproducibly
        across multiple folders when two folders contain files with the same
        original filename).

5. **Idempotency, slot reservation, and consolidation duplicate detection**
   - **Already-formatted files**: Files matching
     `^\d{4}-\d{2}-\d{2}_\d{6}_\d{2,}\.[a-z0-9]+$` whose date/time prefix
     matches their resolved capture timestamp and whose extension already
     matches the normalized target extension (lowercase, `.jpeg` -> `.jpg`) stay
     unchanged and reserve their `_NN` index before assigning slots to newly
     added files in the same second.
   - **In-place mode**: Every valid media file in each directory is renamed in
     place (assigning `_00`, `_01`, and so on); duplicate skipping does not
     leave valid unformatted files un-renamed in in-place mode.
   - **Consolidation mode (`-o <dest>`)**:
     - Existing files in `<dest>` already matching the target format reserve
       their `_NN` slots.
     - Existing unformatted files in `<dest>` remain untouched unless `<dest>`
       is also explicitly included as a source directory.
     - Exact byte-for-byte duplicate detection indexes existing files in `<dest>`
       and candidate source files by exact byte size first, computing SHA-256
       only when byte sizes match (regardless of timestamp, so identical LINE
       downloads saved on different days with different `mtime` are still caught
       without hashing non-matching files).
     - Precedence when byte-identical duplicates exist: an existing file in
       `<dest>` always wins; within a source batch, prefer a copy with real
       embedded capture metadata over an `--fallback-mtime` copy, then prefer
       the earlier timestamp, then deterministic relative source path order,
       then absolute path.
     - Skip exact duplicates as `skipped (duplicate)`, leave the source file
       untouched (never delete duplicates automatically), and do not allocate a
       new `_NN` slot.
     - If one member of a paired group (such as `RAW` + `JPG` or Live Photo) is
       skipped as a duplicate, the remaining sibling keeps the group's capture
       time and aligns to the kept copy's `_NN` when the kept copy has the same
       capture second and every surviving member's name at that `_NN` is free;
       otherwise it receives the next free `_NN` slot. The kept copy's `_NN`
       comes from its canonical name when it is an existing file in `<dest>`,
       or from its planned slot when it is itself being transferred or renamed
       in this run.

6. **Multi-folder preflight validation, overlap protection, and filesystem safety**
   - **Preflight validation**: Before modifying any files, verify all source
     paths exist and are directories, verify `--output` (if provided) is not an
     existing non-directory file, and reject `--copy` when `-o` / `--output` is
     omitted.
   - **Path deduplication**: Canonicalize source directories via
     `Path.resolve()` and deduplicate overlapping inputs (including nested
     subdirectories when `-r` is enabled) so no directory is scanned twice.
   - **Source/destination overlap handling**:
     - If `<dest>` is a subdirectory inside a recursive source tree (for
       example `exif-renamer trip/ -r -o trip/merged/`), automatically exclude
       `<dest>` from source scanning and treat its existing formatted files only
       as destination reservations.
     - If `<dest>` equals one of the source directories (for example
       `exif-renamer trip/ -r -o trip/` or `exif-renamer day1 day2 -o day1`),
       process `<dest>`'s top-level files in place (preserving/normalizing slots)
       and consolidate files from other sources and subdirectories into
       `<dest>`.
   - **APFS case-insensitive safety**: On macOS APFS, case-only renames (such as
     `2026-05-03_143025_00.JPG` -> `2026-05-03_143025_00.jpg`) and swap/chain
     collisions inside a batch execute through a collision-safe two-phase rename
     (via a unique temporary name in the same directory) while verifying no
     unrelated target file is ever overwritten.
   - **Cross-device moves and copies**: When copying (`--copy`) or moving across
     different filesystems/volumes (for example SD card or external SSD to local
     disk, where `os.rename` raises `EXDEV`), copy with metadata preservation
     (`shutil.copy2`) into a unique temporary file inside `<dest>`, atomically
     rename the temporary file to the final target filename, and unlink the
     source file only after the target rename succeeds. Clean up any partial
     temporary file on error, halt immediately on fatal I/O errors (such as
     `ENOSPC`), and return a non-zero exit code.
   - **Safe skipping and untouched remnants**: Ignore hidden files/directories
     (such as `.DS_Store`, `._*` AppleDouble files) and skip symbolic links
     without following them. Leave skipped files (missing metadata or
     duplicates), ignored files, and emptied source directories untouched.

7. **Rename log and sidecar warnings**
   - The log directory is created on demand. If the log cannot be written
     before any file operation starts, abort the run with a non-zero exit code
     instead of renaming without a record.
   - Log rows are appended as each operation succeeds, so a run halted by a
     fatal I/O error still records everything that already changed.
   - Sidecar detection is read-only and never affects pairing, `_NN`
     sequencing, or duplicate detection.

### Explicit non-goals (excluded from MVP)

- Automatically creating date-based (year/month) subdirectories (consolidation
  always flattens into the single user-specified `--output` directory).
- Writing or modifying embedded EXIF/QuickTime metadata inside media files.
- Renaming sidecar files (`.xmp`, `.aae`) in MVP (they are detected and
  reported as warnings only).
- Automatically deleting duplicate source files or emptied source directories.
- Visual or perceptual near-duplicate detection (for example comparing a camera
  original against a LINE-compressed thumbnail), which requires third-party
  image/video decoding libraries and carries false-positive risk on burst shots.
- Heuristic filename date parsing (kept out of MVP to avoid misparsing numeric
  IDs or UTC filenames).
- GUI, web interface, or background folder-watching daemon. MVP is CLI only
  for the author's own use; a native macOS (SwiftUI) GUI may be added later
  if family members need a non-terminal workflow.
- Automated undo/rollback command (the MVP rename log CSV is the manual
  recovery record).

## 4. Data - What are we storing?

No database and no remote storage. The only persistent application output is
one rename log CSV per real run in `~/Library/Logs/exif-renamer/`.
Inputs are one or more local directories (and an optional destination directory)
plus read-only metadata returned in memory by `exiftool -json` (and on-demand
in-memory SHA-256 digests computed only for exact byte-size matches in
consolidation mode). Outputs are renamed, moved, or copied media files on disk
and terminal reports.

## 5. Tech - What stack are we using?

- **Language and runtime**: Python `>=3.13` (`.python-version` pins `3.13`).
- **Environment and packaging**: `uv` with the `uv_build` backend
  (`pyproject.toml`). Never use `pip` or global system Python.
- **Runtime Python dependencies**: Python standard library only (`argparse`,
  `pathlib`, `subprocess`, `json`, `datetime`, `re`, `dataclasses`, `shutil`,
  `hashlib`, `errno`). Using zero third-party runtime packages keeps
  installation lightweight and avoids unnecessary native dependency overhead,
  while Python `3.13` preserves broad wheel compatibility for optional future
  tooling.
- **External CLI dependency**: `exiftool` installed locally via Homebrew
  (`brew install exiftool`). Invoked in batch JSON mode via `-@ -` stdin
  argfiles (chunked when needed) to avoid OS `ARG_MAX` limits and per-directory
  startup overhead across large or deeply nested folder trees, while delivering
  unified support across `HEIC`, `MOV`, `MP4`, and DSLR `RAW` formats. If
  `exiftool` is missing from `PATH`, the CLI exits cleanly with an actionable
  install message.
- **Testing**: `pytest` via `uv`, set up as the first build item before any
  business logic, covering
  metadata parsing, timezone rules, `--fallback-mtime`, Live Photo and
  `RAW`+`JPG` pairing, collision resolution, idempotency, multi-folder
  consolidation, exact file-size + SHA-256 duplicate skipping, overlap handling,
  two-phase APFS renames, cross-device transfer execution, rename log writing,
  and sidecar detection using mocked
  `exiftool` payloads and temporary directories.

## 6. Monetize - How will this make money?

Not applicable. Personal local utility CLI.

## 7. UI/UX - How should this look and feel?

- Straightforward command-line invocation:
  - In-place (one or more directories):
    `exif-renamer <directory> [<directory> ...]`
  - Consolidate into one destination directory:
    `exif-renamer <directory> [<directory> ...] -o <output_dir>`
  - Options:
    - `-r` / `--recursive`: scan non-hidden subdirectories
    - `-o` / `--output <dest>`: consolidate into `<dest>` (move by default)
    - `--copy`: copy instead of move in consolidation mode (requires `-o`)
    - `--dry-run`: preview all planned operations without modifying disk
    - `--assume-video-local`: treat naive QuickTime video timestamps as local
      time instead of UTC (for cameras that store local time)
    - `--fallback-mtime`: fall back to local filesystem `mtime` when embedded
      capture metadata is missing (off by default)
- Clear, scannable stdout output:
  - Planned or applied operations (`old_path -> new_path`), clearly labeled with
    the active mode (rename, move, copy, and `--dry-run`).
  - Concise summary counts: processed (renamed / moved / copied), unchanged
    (already formatted), skipped (missing capture metadata), skipped
    (duplicate), ignored (unsupported or hidden), and errors.
  - Explicit list of skipped media files (with reason) and any errors.
  - A "sidecars not renamed" warning list when applicable.
  - The rename log file path on real runs.
- Standard exit codes: `0` on success (including `--dry-run` and cleanly skipped
  files without errors), non-zero on invalid arguments (such as `--copy`
  without `-o`), missing/invalid paths, missing `exiftool`, or filesystem
  transfer/rename failures.

## 8. Deployment - Where and how will this ship?

- Local CLI package executed with `uv run exif-renamer` during development and
  buildable/installable locally via `uv build` or `uv tool install .`.
- Hosted in a private GitHub repository (`exif-renamer`) with a standard
  `README.md` covering prerequisites (`brew install exiftool`), installation,
  in-place vs consolidation usage examples, `--fallback-mtime`, and safety
  guarantees.
- No cloud hosting, web server, background workers, or secrets.

## 9. Usage model and constraints

- **Usage model**: Local, single-user CLI running on trusted personal media
  directories (including external volumes such as SD cards or SSDs).
- **Data-integrity boundary**: In-place renames and cross-folder moves carry
  data-loss risk if collisions, case-insensitive APFS renames, overlapping
  source/destination paths, or cross-device transfers are mishandled. Strict
  non-overwrite checks, two-phase renaming, temp-file atomic cross-device
  transfers (unlink source only after target rename succeeds), symlink skipping,
  never auto-deleting duplicates or source folders, and skipping files without
  valid metadata by default (unless `--fallback-mtime` is explicitly requested)
  are mandatory safety invariants. Every real run must leave a rename log of
  completed operations.
- **Explicit non-requirements**: No authentication, network calls, multi-tenant
  isolation, or remote API integration.

## 10. Decisions, Assumptions, and TODOs

### Confirmed decisions

- Target filename pattern is `YYYY-MM-DD_HHMMSS_NN.<ext>` with lowercase
  extensions (`.jpeg`/`.JPEG` normalized to `.jpg`) and `_00`-based sequence
  numbering.
- Support both photos and videos, specifically iPhone `HEIC`/`MOV`, DSLR `RAW`,
  and common `JPG`/`MP4` formats.
- Option A stem-based pairing keeps same-directory `RAW` + `JPG` and iPhone
  Live Photo `HEIC`/`JPG` + `MOV` aligned on the same `_NN` number; Live Photo
  `.mov` clips align to their companion still photo's timestamp when matched by
  Apple `ContentIdentifier` or within 3 seconds without conflicting tags.
- CLI accepts one or more source directories: without `-o` / `--output`, each
  directory renames in place with per-directory `_NN` scoping; with `-o <dest>`,
  files consolidate into `<dest>` (move by default, `--copy` optional, auto-create
  `<dest>`, global `_NN` collision avoidance).
- In consolidation mode, exact byte-for-byte duplicates are detected globally
  across `<dest>` and the source batch via exact byte size first and SHA-256 on
  size matches (catching repeated `--copy` runs, overlapping backups, and
  identical LINE downloads saved on different days) and skipped safely without
  deleting source files.
- Missing capture metadata skips files by default (no silent `mtime` guessing);
  provide opt-in `--fallback-mtime` to fall back directly to local filesystem
  `mtime` (without heuristic filename regex parsing) for EXIF-stripped files
  such as LINE downloads.
- Visual or perceptual near-duplicate detection (such as comparing camera
  originals against LINE-compressed thumbnails) is explicitly excluded from MVP.
- Existing unformatted files in `<dest>` remain untouched unless `<dest>` is
  also passed as a source; skipped/ignored files and emptied source folders
  remain untouched.
- Default single-level scan, optional `-r`/`--recursive`, `--dry-run` preview,
  never overwrite, idempotent re-runs, and local `exiftool` (`brew install
  exiftool`) via Python standard library batch calls (`-@ -` stdin argfiles)
  with explicit video timezone rules and `--assume-video-local`.
- Naive QuickTime video timestamps default to UTC; `--assume-video-local`
  opts out per run. This replaces the earlier `--assume-video-utc` opt-in,
  which never shipped in a CLI release.
- MVP is CLI only, for the author's own use. A native macOS (SwiftUI) GUI is
  a possible later addition if family members need it, so core planning and
  execution logic must stay independent of the CLI layer.
- Every real run writes a rename log CSV to `~/Library/Logs/exif-renamer/`.
- Sidecar files (`.aae`, `.xmp`) are detected and reported as warnings, never
  modified, in MVP.
- `pytest` is set up as the first build item and gates all logic steps.

### Working assumptions

- Other extensions keep their original spelling in lowercase (for example `.tif`
  stays `.tif`, `.tiff` stays `.tiff`).
- Hidden files, `._*` AppleDouble files, and non-media extensions are ignored
  without error; symlinks are skipped safely.
- When same-stem files collide on their normalized target extension (for example
  `IMG_0001.JPG` and `IMG_0001.jpeg`) and have different contents, they split
  deterministically into `_00.jpg` and `_01.jpg`.
- In consolidation mode, `--copy` and cross-device moves preserve file
  timestamps via `shutil.copy2`.

### Open TODOs

- Revisit optional future enhancements only after MVP ships: native macOS
  (SwiftUI) GUI if family members need it, automated undo from rename logs,
  sidecar renaming (`.xmp`/`.aae`), `--timezone` override for UTC-only travel
  videos, read-only perceptual near-duplicate review reporting,
  format-specific filename date parsing, or date-based folder organization.
