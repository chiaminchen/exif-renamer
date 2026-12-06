# Feature: Pairing, collision sequencing, and idempotent rename planner

**From build-plan:** feature 3
**Build attempt:** 1
**Branch:** feature/pairing-collision-sequencing-and-idempotent-rename-planner
**Status:** verified

## Goal

Turn the `CaptureInfo` results of one directory into a deterministic rename
plan: each resolved file gets a target name `YYYY-MM-DD_HHMMSS_NN.<ext>` in the
same directory, paired files (RAW + JPG, Live Photo still + `.mov`) share one
`_NN`, distinct captures in the same second get distinct `_NN`, and a rerun on
already-renamed files plans no change. This is a pure planning layer for
in-place mode: it touches no files and is not yet reachable from the CLI.

## In scope

- **Target names**
  - `YYYY-MM-DD_HHMMSS_NN.<ext>`, `_NN` always present, zero-padded to two
    digits and growing naturally (`_100`).
  - Extension lowercased; `.jpeg` becomes `.jpg`; every other extension keeps
    its spelling (`.tif` stays `.tif`, `.tiff` stays `.tiff`, `.heif` stays
    `.heif`).
- **Pairing (Option A), within one directory only**
  - Candidates share the same stem, compared case-insensitively.
  - Same-second rule: same-stem resolved files whose capture times are equal
    share one group (covers RAW + JPG, and HEIC + JPG).
  - Live Photo rule: a same-stem `.mov` joins a still group (a group holding a
    `.heic`, `.heif`, `.jpg`, or `.jpeg`) when both carry the same
    `ContentIdentifier`, or when neither side conflicts (not both present and
    different) and their capture times are within 3 seconds. The `.mov` takes
    the still group's capture time and slot.
  - A `.mov` whose status is `missing_metadata` but whose `ContentIdentifier`
    matches a same-stem still group joins it and takes its time (the plan's
    `ContentIdentifier` rule does not require the `.mov` timestamp).
  - Same-stem files that match neither rule stay in separate groups.
- **Same-stem extension collisions**: when two members of one group normalize
  to the same target extension (`IMG_0001.JPG` and `IMG_0001.jpeg`), a member
  already named exactly as its target stays first, otherwise the member that
  sorts first by original filename stays; each other one becomes its own
  group with the same capture time and gets its own slot. The same preference
  decides which group keeps a contested claimed slot, so reruns stay stable.
- **Idempotent slot reservation**
  - A file whose stem matches `YYYY-MM-DD_HHMMSS_NN` and whose date/time prefix
    equals its group's capture time claims slot `NN` for that group.
  - If its extension is already normalized it plans `unchanged`; otherwise it
    plans a rename to the same stem with the normalized extension (for
    example the case-only `..._00.JPG` to `..._00.jpg`).
  - Claimed slots are reserved before any other group in that second is
    assigned.
- **Deterministic sequencing per capture second**
  - Unclaimed groups are ordered by sub-second value, then original filename,
    then path relative to the source root, and each takes the lowest free
    slot starting at `_00`.
  - A slot is free only when no other group in that second holds it and none
    of the group's target names is occupied by a file outside the plan.
- **Occupied names**: the caller passes every entry name in the directory.
  Names of files outside the plan (skipped media, unsupported files) count as
  occupied, compared case-insensitively (APFS), so a target never lands on an
  existing unrelated file.
- **Skipped files**: inputs with status `missing_metadata` (except a joined
  Live Photo `.mov`) or `error` pass through as skipped with their reason and
  are never planned.

## Out of scope

- Scanning directories, CLI flags, and executing renames, including two-phase
  APFS swaps and the never-overwrite check at execution time (feature 4).
- Recursive traversal and calling the planner per subdirectory (feature 5).
- Consolidation into `-o <dest>`, cross-directory `_NN` scope, `<dest>`
  reservations, byte-identical duplicate detection, and the
  "sibling aligns to a duplicate's slot" rule (feature 6).
- Sidecar detection and the rename log (feature 4).

## Build loop

`workflow.stepReview` is `feature`: implement all steps, then present one
review packet. `workflow.checkpointCommits` is `disabled`, so there are no
per-step checkpoint commit prompts. `/complete` creates the final feature
commit. Tests are a gate: `uv run pytest` must pass.

## Build steps

- [x] 1. **Naming primitives** - Add `src/exif_renamer/naming.py` with target
  extension normalization, target name formatting, and a parser that returns
  the capture time and `NN` from a formatted stem (or `None`).
  **Done when:** tests cover `.JPEG`/`.jpeg`/`.JPG` to `.jpg`, `.HEIC` to
  `.heic`, `.tif`/`.tiff` kept, `_00`, `_09`, `_10`, `_100`, and stems that
  look formatted but are invalid (bad date, one-digit `NN`, extra text).
  `uv run pytest` passes.

- [x] 2. **Grouping** - Add `src/exif_renamer/planner.py` with internal grouping
  that applies the same-second rule, the Live Photo rule (identifier match,
  3-second window without conflict, `missing_metadata` `.mov` joining by
  identifier), and the extension-collision split.
  **Done when:** tests cover `DSC0100.ARW` + `DSC0100.JPG` sharing a group;
  `IMG_0001.HEIC` + `IMG_0001.MOV` pairing by identifier even when 10 seconds
  apart; pairing within 3 seconds without identifiers; no pairing when
  identifiers conflict or the gap is 4 seconds; the `.mov` taking the still's
  time; `IMG_0001.JPG` + `IMG_0001.jpeg` splitting; and same-stem files in
  different seconds staying separate. `uv run pytest` passes.

- [x] 3. **Sequencing and the plan result** - Add
  `plan_directory(captures, *, existing_names, source_root=None)` returning a
  `DirectoryPlan` with planned operations and skipped files, applying claims,
  occupied names, ordering, and lowest-free-slot assignment.
  **Done when:** tests cover three distinct captures in one second getting
  `_00`/`_01`/`_02` in sub-second then filename order; a claimed `_01`
  forcing a new file to `_00` and the next to `_02`; a case-only extension
  rename keeping its slot; an occupied skipped file's name being skipped over;
  skipped inputs reported with their reason; mixed directories rejected; and a
  plan applied to names then replanned yielding only `unchanged`.
  `uv run pytest` passes.

## Files / areas

- `src/exif_renamer/naming.py` (new) - extension normalization, name format,
  formatted-stem parser
- `src/exif_renamer/planner.py` (new) - grouping, sequencing,
  `plan_directory`, result types
- `tests/test_naming.py`, `tests/test_planner.py` (new)
- `src/exif_renamer/capture.py` is read only (`CaptureInfo` is the input); no
  changes. `main()` stays unchanged until feature 4.

## Data / contracts

Input: `Sequence[CaptureInfo]` from feature 2, all with the same parent
directory; otherwise `plan_directory` raises `ValueError`.

`existing_names: Collection[str]` - every entry name currently in that
directory. `source_root: Path | None` - the source directory for relative-path
ordering; `None` means the directory itself.

`PlannedOperation` (frozen dataclass):

- `operation` (`"rename"` | `"unchanged"`)
- `source` (`Path`), `target` (`Path`, same directory)
- `capture_time` (`datetime`) - the group time actually used
- `seq` (`int`) - the assigned `_NN`

`SkippedFile` (frozen dataclass):

- `path` (`Path`)
- `reason` (`"missing_metadata"` | `"error"`; feature 6 adds `"duplicate"`,
  feature 4 adds `"ignored"`)
- `detail` (`str | None`) - the exiftool error message when present

`DirectoryPlan` (frozen dataclass):

- `operations` (`tuple[PlannedOperation, ...]`) - sorted by target name
- `skipped` (`tuple[SkippedFile, ...]`) - in input order

Ordering details recorded here as decisions:

- Sub-second values compare as decimal fractions (`"5"` is 0.5, `"012"` is
  0.012); a missing value compares as 0.
- Filename comparison uses the casefolded name, then the exact name.
- A group's ordering key comes from its first member by that same filename
  order; for a Live Photo group the still is the representative.
- Lowest free slot fills gaps (a claimed `_01` alone means the next new file
  gets `_00`).

## Testing

- Pure unit tests with hand-built `CaptureInfo` values and name sets; no
  exiftool, no filesystem writes.
- Idempotency test: apply each planned target name to the inputs in memory,
  rebuild `CaptureInfo` with the new paths, replan, and expect only
  `unchanged`.
- Command: `uv run pytest`.

## Notes for the AI

- Standard library only. Keep grouping and sequencing as plain functions over
  frozen dataclasses so feature 6 can reuse them with a different scope.
- The plan's extension-collision text says files with different content split
  into separate slots. In in-place mode identical content splits too, because
  in-place mode never skips valid files; content comparison belongs to
  feature 6's duplicate detection. Call this out in the review handoff.
- Formatted-stem claims use the group's capture time, so a Live Photo `.mov`
  renamed with its still's time keeps its slot on reruns even though its own
  timestamp is 1 to 2 seconds earlier.
- A file named in the target format whose prefix no longer matches its capture
  time (for example after the UTC fix) is treated as unformatted and renamed.


<!-- blueprint:completion {"schemaVersion":2,"specBytes":9352,"specSha256":"064b8a8b4191b90da03e1477438c940647c50013a76631e9dcabf9ac81ede69f","branch":"refs/heads/feature/pairing-collision-sequencing-and-idempotent-rename-planner","head":"14d1e550329fa0bc4d26c375209254f4d098e697","baseRef":"refs/heads/main","baseCommit":"14d1e550329fa0bc4d26c375209254f4d098e697","sourceTree":"eba9586e32a4f78ee0a66711de94fe8c9648f55a","landing":"local-merge","absentOptional":[]} -->

## Try it now

Run or do:

```bash
uv run python -c '
from datetime import datetime, timedelta
from pathlib import Path
from exif_renamer.capture import CaptureInfo
from exif_renamer.planner import plan_directory
t = datetime(2026, 5, 3, 14, 30, 25)
c = lambda n, dt=t, cid=None: CaptureInfo(Path("/d") / n, "photo", "resolved", dt, "metadata", content_identifier=cid)
caps = [c("IMG_0001.HEIC", cid="A"), c("IMG_0001.MOV", t - timedelta(seconds=2), "A"), c("DSC0100.ARW"), c("DSC0100.JPG")]
for op in plan_directory(caps, existing_names=[x.path.name for x in caps]).operations:
    print(op.source.name, "->", op.target.name)
'
```

Expected:

```text
DSC0100.ARW -> 2026-05-03_143025_00.arw
DSC0100.JPG -> 2026-05-03_143025_00.jpg
IMG_0001.HEIC -> 2026-05-03_143025_01.heic
IMG_0001.MOV -> 2026-05-03_143025_01.mov
```

This proves: a RAW + JPG pair and a Live Photo whose `.mov` is 2 seconds
earlier each share one slot, and the two groups in the same second take `_00`
and `_01` in filename order.
