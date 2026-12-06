# Feature: ExifTool metadata reader and capture timestamp resolver

**From build-plan:** feature 2
**Build attempt:** 1
**Branch:** feature/exiftool-metadata-reader-and-capture-timestamp-resolver
**Status:** verified

## Goal

Given a list of media file paths, read their metadata in batch through the
local `exiftool` and resolve each file's capture time as a naive local
wall-clock `datetime` (second precision), following the plan's photo/video tag
priority and timezone rules. Files without a valid capture timestamp are
flagged as missing metadata, unless the caller opts into the `mtime` fallback.
The result also carries the sub-second value and Apple `ContentIdentifier`
that feature 3 needs for ordering and Live Photo pairing.

This is a library layer only. It changes no files on disk and is not yet
reachable from the CLI.

## In scope

- Classify supported extensions (case-insensitive) as `photo` or `video`:
  - Photos: `.jpg .jpeg .heic .heif .png .webp .tif .tiff .dng .cr2 .cr3 .arw
    .nef .raf .orf .rw2 .pef .srw`
  - Videos: `.mov .mp4 .m4v .3gp .mts .m2ts .avi .mkv`
  - Anything else is unsupported (`None`).
- Detect `exiftool` on `PATH`. When missing, raise a dedicated error whose
  message includes the install hint `brew install exiftool`.
- Batch-read metadata with `exiftool -@ -` (arguments and paths sent on stdin),
  JSON output, chunked so one call never handles more than a fixed number of
  paths.
- Tags read:
  - Timestamps: `EXIF:DateTimeOriginal`, `EXIF:CreateDate`,
    `XMP:DateTimeOriginal`, `Keys:CreationDate`, `QuickTime:CreationDate`,
    `QuickTime:DateTimeOriginal`, `QuickTime:CreateDate`,
    `QuickTime:MediaCreateDate`, `QuickTime:TrackCreateDate`
  - Ordering: `EXIF:SubSecTimeOriginal`
  - Live Photo: `Apple:ContentIdentifier`, `QuickTime:ContentIdentifier`,
    `Keys:ContentIdentifier`
- Timestamp priority:
  - Photos: `EXIF:DateTimeOriginal` -> `EXIF:CreateDate` ->
    `XMP:DateTimeOriginal`
  - Videos: `Keys:CreationDate` -> `QuickTime:CreationDate` (only when it
    carries an explicit offset or `Z`) -> `EXIF:DateTimeOriginal` /
    `QuickTime:DateTimeOriginal` -> `QuickTime:CreateDate` ->
    `QuickTime:MediaCreateDate` -> `QuickTime:TrackCreateDate`
  - The first tag holding a valid timestamp wins; an invalid value falls
    through to the next tag.
- Timezone rules:
  - Explicit numeric offset (`+08:00`): keep the recorded wall-clock time and
    drop the offset.
  - `Z`: convert from UTC to the local timezone.
  - Naive: keep the wall-clock time as-is. With `assume_video_utc=True`, naive
    `QuickTime:CreateDate`, `QuickTime:MediaCreateDate`, and
    `QuickTime:TrackCreateDate` on videos are treated as UTC and converted to
    the local timezone. No other tag is affected by this option.
- Reject invalid and zero timestamps, such as `0000:00:00 00:00:00`, blank
  values, and out-of-range dates.
- Missing capture metadata: report status `missing_metadata` by default. With
  `fallback_mtime=True`, use the file's filesystem `mtime` in the local
  timezone, with `time_source="mtime"`. Never parse dates from filenames.
- Files exiftool cannot read (an `Error` in its record, or absent from its
  output) get status `error` with the message. The `mtime` fallback does not
  apply to them (see Notes).

## Out of scope

- CLI arguments and wiring (`--assume-video-utc` and `--fallback-mtime` become
  CLI flags in feature 4; here they are keyword parameters).
- Directory scanning, hidden-file, and symlink rules (features 4 and 5).
- Pairing, Live Photo timestamp inheritance, `_NN` sequencing, and target names
  (feature 3).
- File size, SHA-256, and duplicate detection (feature 6).
- Sidecar detection, the rename log, and any file operation (feature 4).
- `--timezone` override (post-MVP).

## Build loop

`workflow.stepReview` is `feature`: implement all steps, then present one
review packet for the whole feature. `workflow.checkpointCommits` is
`disabled`, so there are no per-step checkpoint commit prompts. `/complete`
creates the final feature commit.

Tests are a gate: `uv run pytest` must pass before the feature is reviewed.

## Build steps

- [x] 1. **exiftool wrapper** - Add `src/exif_renamer/exiftool.py` with
  `ensure_exiftool()` (raises `ExiftoolNotFoundError` with the install hint),
  and `read_metadata(paths)`, which sends the argfile on stdin, parses JSON,
  chunks paths, and returns one raw record per input path. Confirm the exact
  JSON key shape produced by the chosen group option with a real `exiftool`
  run on a temporary JPEG fixture, and record the mapping from plan tag names
  to output keys in a single constant.
  **Done when:** unit tests with a fake subprocess runner cover argfile
  content, chunk boundaries, a missing binary, a partial failure (one bad file
  among good ones), and a total failure; and an integration test (skipped when
  `exiftool` is absent) writes `DateTimeOriginal` into a temporary JPEG and
  reads it back through `read_metadata`. `uv run pytest` passes.

- [x] 2. **Extension classification and timestamp parsing** - Add
  `src/exif_renamer/media.py` with the extension sets and `media_kind(path)`.
  Add a pure parser in `src/exif_renamer/capture.py` that turns an exiftool
  date string into a wall-clock value plus its zone form (offset, `Z`, or
  naive), rejecting invalid and zero values.
  **Done when:** tests cover upper and lower case extensions, unsupported
  extensions, offset / `Z` / naive values, fractional seconds, zero dates,
  blank values, and out-of-range dates. `uv run pytest` passes.

- [x] 3. **Capture resolver and batch entry point** - In `capture.py`, add
  `resolve_capture(...)` applying the priority, timezone, `assume_video_utc`,
  sub-second, `ContentIdentifier`, and `fallback_mtime` rules to one raw
  record, and `resolve_captures(paths, *, assume_video_utc=False,
  fallback_mtime=False)` that calls `ensure_exiftool()` and `read_metadata`
  once per batch and returns one `CaptureInfo` per path in input order.
  **Done when:** tests with mocked records cover each priority level
  (including fall-through past an invalid tag), iPhone `MOV` with
  `Keys:CreationDate` offset, naive `QuickTime:CreationDate` being skipped,
  `Z` conversion, naive camera `MP4` kept as-is, the same file under
  `assume_video_utc=True`, missing metadata with and without
  `fallback_mtime`, an exiftool error record not falling back to `mtime`,
  `SubSecTimeOriginal`, and each `ContentIdentifier` source. `uv run pytest`
  passes.
- [x] 4. **Surface exiftool read errors** (from `/check`) - exiftool omits
  `ExifTool:Error` from JSON when specific tags are requested, so unreadable
  files looked like missing metadata and took the `mtime` fallback. Request
  `ExifTool:Error` with the other tags.
  **Done when:** the real-exiftool integration test reads a file with an
  invalid format and gets `status="error"` with exiftool's message, both with
  and without `fallback_mtime`. `uv run pytest` passes.

## Files / areas

- `src/exif_renamer/media.py` (new) - supported extensions, `media_kind`
- `src/exif_renamer/exiftool.py` (new) - binary detection, batch reader, errors
- `src/exif_renamer/capture.py` (new) - parsing, `CaptureInfo`, resolvers
- `tests/test_media.py`, `tests/test_exiftool.py`, `tests/test_capture.py`
  (new)
- `src/exif_renamer/__init__.py` and `tests/test_cli.py` stay unchanged; the
  CLI is replaced in feature 4.

## Data / contracts

`CaptureInfo` (frozen dataclass), the contract feature 3 builds on:

- `path` (`Path`) - the input path, unchanged
- `kind` (`"photo"` | `"video"`)
- `status` (`"resolved"` | `"missing_metadata"` | `"error"`)
- `capture_time` (`datetime | None`) - naive local wall clock, microseconds
  set to 0; `None` unless `status == "resolved"`
- `time_source` (`"metadata"` | `"mtime"` | `None`)
- `source_tag` (`str | None`) - plan-level tag name used, such as
  `Keys:CreationDate`
- `subsec` (`str | None`) - raw `SubSecTimeOriginal` digits
- `content_identifier` (`str | None`) - first non-empty value in the order
  `Apple`, `Keys`, `QuickTime`
- `error` (`str | None`) - exiftool message when `status == "error"`

Errors:

- `ExiftoolNotFoundError` - binary not on `PATH`; message names
  `brew install exiftool`
- `ExiftoolError` - the process failed with no usable output, or the output is
  not valid JSON

exiftool invocation contract:

- Command `exiftool -@ -`; stdin holds one argument per line: `-json`, group
  output option, `-a`, `-charset`, `filename=utf8`, the tag list as
  `-<Group>:<Tag>`, then the paths. Never use `-api QuickTimeUTC`, because the
  resolver applies UTC rules itself.
- Paths are sent as absolute paths on `#[CSTR]` argfile lines (C-string
  escapes), so names containing newlines, backslashes, or a leading `-` are
  read correctly. Verified against exiftool 13.65.
- A non-zero exit with partial JSON still yields records for the files that
  were read; missing paths become errors.
- Chunk size is an internal constant (start with 500 paths).

## Testing

- Unit tests use a fake runner injected into the exiftool wrapper and
  hand-written JSON records, so they need neither `exiftool` nor real media.
- Local timezone is an injectable parameter (default: system local) so `Z`,
  `assume_video_utc`, and `mtime` tests are deterministic.
- `mtime` tests set file times with `os.utime` on files under `tmp_path`.
- One integration test runs the real `exiftool` against a temporary JPEG
  fixture built in the test, and is skipped when `exiftool` is not installed.
  It never touches user media.
- Command: `uv run pytest`.

## Notes for the AI

- Standard library only at runtime (`subprocess`, `json`, `shutil`,
  `datetime`, `pathlib`, `dataclasses`, `re`).
- `Keys:CreationDate` and `QuickTime:CreationDate` share the family-0 group
  `QuickTime`, so output uses `-G0:1`, whose keys read
  `<family0>[:<family1>]:<Tag>` (for example `QuickTime:Keys:CreationDate`).
  A plan tag `<Group>:<Tag>` matches a key containing that group and tag;
  `QuickTime:*` matches exclude `Keys` keys. Confirmed on a JPEG and on a
  hand-built minimal MOV; not yet on a real iPhone `MOV`.
- With `-a`, a track tag can appear once per track; use the first valid value.
- Match `SourceFile` against the exact absolute path string that was sent,
  then map it back to the input `Path`, so results stay aligned even with
  macOS NFD filenames.
- Decision recorded here: unreadable files (`status="error"`) do not use the
  `mtime` fallback, because the fallback exists for EXIF-stripped files such as
  LINE downloads, not for corrupt or unparseable ones. Feature 4 reports them as
  errors.
- Keep `main()` untouched; no CLI behavior changes in this feature.


<!-- blueprint:completion {"schemaVersion":2,"specBytes":10716,"specSha256":"3d6a6d34ca1610a0a5726a25953e6b9e5ed992714c5236e0c229131b92736b42","branch":"refs/heads/feature/exiftool-metadata-reader-and-capture-timestamp-resolver","head":"ead21c630d08a03a6c9dde8d24284d5f9da86518","baseRef":"refs/heads/main","baseCommit":"ead21c630d08a03a6c9dde8d24284d5f9da86518","sourceTree":"c4ba7c4fbbb993a7cfe9664cd5cd94808d991804","landing":"local-merge","absentOptional":[]} -->

## Try it now

Run or do:

```bash
uv run python -c '
import tempfile
from pathlib import Path
from exif_renamer.capture import resolve_captures
d = Path(tempfile.mkdtemp())
(d / "broken.heic").write_bytes(bytes(range(40)))
[i] = resolve_captures([d / "broken.heic"], fallback_mtime=True)
print(i.status, i.capture_time, i.error)
'
```

Expected:

```text
error None File format error
```

This proves: a file with an invalid format is reported as `error` and never
falls back to `mtime`, even with `fallback_mtime=True`.
