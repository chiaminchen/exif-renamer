# Feature: Consolidation duplicate detection

**From build-plan:** feature 6c
**Build attempt:** 1
**Branch:** feature/consolidation-duplicate-detection
**Status:** verified

## Goal

In consolidation mode (`-o <dest>`), never move or copy a file whose bytes
already exist in `<dest>` or earlier in the same batch. Index candidates by
byte size, hash SHA-256 only on size matches, keep one file per identical set
by the documented precedence, and report the rest as `skipped (duplicate)`
without allocating an `_NN` slot. A paired sibling (RAW + JPG, Live Photo)
whose partner was skipped stays next to the kept copy's `_NN` when it can.

## In scope

- Duplicate detection in consolidation mode only (`-o`, both move and
  `--copy`, real runs and `--dry-run`). In-place mode is unchanged: every
  valid file is still renamed, with no duplicate skipping.
- Index set:
  - **Existing `<dest>` files:** the media files at the top level of `<dest>`
    as `scan_directory(destination).media` lists them (supported extensions,
    regular, non-hidden, non-symlink). None when `<dest>` does not exist yet.
    This includes `<dest>` when it sits inside a recursive source (excluded
    from scanning, reservations only).
  - **Source candidates:** every capture that is a member of a planned group
    (the files that would otherwise be moved, copied, or renamed). Files
    skipped for missing metadata or read errors are not candidates and keep
    their existing reason. When `<dest>` is also a source under `-r`, files in
    `<dest>` subdirectories are ordinary source candidates (they are
    transferred into `<dest>`), not `<dest>` files.
- Size first (`os.stat().st_size`), SHA-256 only within a size bucket that
  holds at least one source candidate and at least two files. Each file is
  hashed at most once per run (`hashlib.file_digest`).
- Precedence within one identical-content set (the first wins, the rest are
  duplicates of it):
  1. Existing `<dest>` file. When `<dest>` is also a source, its top-level
     files count as existing `<dest>` files: they are never skipped as
     duplicates (that level is processed in place, and in-place never skips
     duplicates). Among several `<dest>` files, the first by name
     (casefold, then exact) is the keeper.
  2. Real metadata (`time_source == "metadata"`) over `--fallback-mtime`
     (`"mtime"`) or no own timestamp (a joined Live Photo `.mov`).
  3. Earlier timestamp (the group capture time the file would be named with).
  4. Relative path from its source root (POSIX form), then absolute path as
     the final deterministic tie-break.
- A duplicate is skipped: no operation, no log row, no slot, never deleted or
  modified; with move, it stays in its source.
- Reporting:
  - Per-file line on stdout: `skipped (duplicate): <path> (same as <keeper>)`.
  - Summary in consolidation mode gains `N skipped (duplicate)` right after
    `skipped (missing metadata)`. The in-place summary line is unchanged.
  - Duplicates are not errors; they do not change the exit code.
  - No sidecar warning for a duplicate (it is not processed).
- Paired-sibling slot reuse: when a duplicate is removed from a group and other
  members survive, the remaining group keeps its capture time and prefers the
  keeper's `_NN` when the keeper's capture second equals the group's and every
  surviving member's target name at that seq is free (not an existing
  `<dest>` name and not the target of another planned operation). Otherwise it
  takes the next free slot in the normal order. The keeper's slot is:
  - **Unplanned `<dest>` keeper** (not itself a capture): only when its
    current name is canonical, via `parse_formatted_stem`. The preferred group
    is assigned in the claim phase, before ordinary groups of that second, so
    no other group takes that name first.
  - **Planned keeper** (a `<dest>`-as-source top-level file being renamed or
    left unchanged, or a source file in another group): its planned capture
    time and assigned seq, never its old name. The preferred group is assigned
    after all other groups of that second, so the keeper's seq is known.
  - The preferred group is checked at name level only: it may share the
    keeper's seq (bypassing the per-seq `taken` rule) as long as its own
    target names are free. Ordinary groups still never take a seq already
    assigned to a planned group.
- Hash/stat failures:
  - A source candidate that cannot be read is reported once as
    `error: <path>: <message>`, counted in errors, and not transferred. Its
    surviving group siblings are treated like duplicate removal (keep capture
    time, next free slot) but get no preferred seq.
  - A `<dest>` file that cannot be read is reported once the same way and
    dropped from the index; the run continues (never-overwrite still prevents
    data loss). When it is also a planned capture (`<dest>` is a source), it is
    still renamed or left unchanged as planned, and no extra `SkippedFile` is
    created for it.

## Out of scope

- Perceptual or near-duplicate detection, duplicate deletion, duplicate review
  (project non-goals).
- Duplicates among `<dest>` files themselves, or among files in the same
  in-place scope.
- Duplicate detection in in-place mode. Indexing `<dest>` subdirectories as
  `<dest>` files (they count only as source candidates when `<dest>` is a
  recursive source).
- README and packaging (feature 7).
- Re-checking content at execution time (the executor already refuses to
  overwrite any target).

## Build loop

`workflow.stepReview` is `feature`: build all steps, then stop once for review
of the whole feature. `workflow.checkpointCommits` is `disabled`: no
checkpoint commits between steps. `/complete` creates the final feature commit
on `feature/consolidation-duplicate-detection`. Run `uv run pytest` after every
step.

## Build steps

- [x] **1. Content index and duplicate selection (`duplicates.py`).**
  New module `src/exif_renamer/duplicates.py` with the size-then-SHA-256 index
  and precedence selection. Inputs: existing `<dest>` file paths and source
  candidates carrying path, time source, capture time, and relative path.
  Output: a mapping duplicate path -> keeper path, plus per-file read errors.
  Only stat/hash I/O; no knowledge of slots or the CLI.
  **Done when** `tests/test_duplicates.py` covers: different sizes never
  hashed (assert via an injected or spied hasher), same size different content
  not duplicates, `<dest>` keeper wins over any source, metadata over mtime,
  earlier timestamp, relative-path then absolute-path tie-break, three-way
  identical set (one keeper, two duplicates), `<dest>`-only buckets ignored,
  each file hashed once, unreadable source and unreadable `<dest>` file
  reported as errors; `uv run pytest` passes.

- [x] **2. Planner: drop duplicates and reuse the keeper's slot.**
  In `src/exif_renamer/planner.py`, extend `SkippedFile.reason` with
  `"duplicate"` (keeper in `detail`). Let `plan_consolidation` accept the
  existing `<dest>` files and a duplicate finder (default: the step 1 module),
  build the candidate list from planned group members, remove duplicates from
  their groups (dropping groups left empty), turn read errors into
  `SkippedFile(..., "error", message)`, and assign slots with the preferred-seq
  rule above. Today `_plan` labels every unplanned capture `missing_metadata`
  or `error` (`planner.py` skipped tuple); build duplicate and hash-error
  skips explicitly from the finder result instead of inferring them from "not
  planned". `plan_directory` (in-place) is untouched.
  **Done when** `tests/test_planner.py` covers: a duplicate allocates no slot
  (the next file takes `_00`), RAW + JPG with the JPG identical to
  `<dest>/…_03.jpg` plans the RAW as `…_03.cr2`, the same case with
  `…_03.cr2` already in `<dest>` falls back to the next free slot, a keeper
  with a different capture second gives no reuse, a Live Photo whose still is
  a duplicate keeps the `.mov` at the still's time, a keeper among sources
  shares its seq with the other batch's surviving sibling, a `<dest>`-as-source
  keeper being renamed gives its planned seq (not its old name's), a
  `<dest>`-as-source top-level file is never skipped, a `<dest>` subdirectory
  file under `-r` identical to a top-level `<dest>` file is skipped, a pair
  member with a hash error leaves its sibling planned at the next free slot,
  duplicate / missing-metadata / error skips carry their own reasons, and all
  existing planner tests still pass.

- [x] **3. CLI wiring and reporting.**
  In `src/exif_renamer/cli.py`, pass the `<dest>` media files (from the
  existing `scan_directory(destination)` call) into planning, print
  `skipped (duplicate): <path> (same as <keeper>)`, add the consolidation
  summary count, and count hash/stat errors in errors. `_print_skipped` and
  `_report` currently treat every non-error skip as missing metadata
  (`missing = len(skipped) - read_errors`); count each reason separately.
  **Done when** `tests/test_cli.py` covers with real temp files and the fake
  reader: a copy run skips a source identical to a `<dest>` file and leaves it
  in place with no log row; a move run between two sources keeps the earlier
  one and leaves the duplicate in its source; `--dry-run` reports the same
  skips without touching files; the summary shows `1 skipped (duplicate)`,
  `0 skipped (missing metadata)`, and exit code 0; in-place summaries are unchanged; `uv run pytest` passes.

## Files / areas

- `src/exif_renamer/duplicates.py` (new) - size index, lazy SHA-256,
  precedence.
- `src/exif_renamer/planner.py` - `SkippedFile.reason`, `plan_consolidation`
  signature and group filtering, `_assign_slots` preferred seq.
- `src/exif_renamer/cli.py` - `_plan_consolidation`, `run` (`<dest>` media
  list), `_print_skipped`, `_report` summary.
- `tests/test_duplicates.py` (new), `tests/test_planner.py`,
  `tests/test_cli.py`.

## Data / contracts

- No persisted data. Rename log CSV format unchanged; duplicates add no rows.
- `SkippedFile.reason`: `"missing_metadata" | "error" | "duplicate"`; for
  `"duplicate"`, `detail` is the keeper's absolute path as a string.
- Content identity: equal `st_size` and equal SHA-256 hex digest.
- Output lines (stdout): `skipped (duplicate): <path> (same as <keeper>)`;
  consolidation summary
  `Summary: <n> moved|copied, <n> renamed, <n> unchanged, <n> skipped (missing metadata), <n> skipped (duplicate), <n> ignored, <n> errors`
  (dry-run uses the existing `would <kind>` wording).

## Testing

`uv run pytest` (no lint, typecheck, or Verify command configured). Baseline
before this feature: 273 passed. New tests use real files under `tmp_path`
for hashing, with an injectable hasher only where the test must prove a file
was not hashed.

## Notes for the AI

- Keep planning and execution independent of the CLI layer.
- The planner currently treats `existing_names` as the only view of `<dest>`;
  the new `<dest>` file list is for content only and does not change slot
  occupancy rules.
- When `<dest>` is also a source, the same paths appear both as `<dest>` files
  and as captures; rank them as `<dest>` files and never mark them duplicates.
- Do not read or hash any file in in-place mode.
- Avoid hashing when the size bucket has no source candidate.
- Recorded assumptions (reversible, not product-blocking):
- "The duplicate's `_NN`" means the kept copy's slot, so a split pair lands
  beside the copy that was kept.
- Only top-level supported media files in `<dest>` are indexed, matching the
  files the scanner already recognizes.
- The `(same as <keeper>)` suffix and summary placement are new output wording.
- Spec check: fresh subagent, 5 findings: 0 dropped, 4 fixed, 1 need you.
- Decided by the user: slot reuse also applies when the keeper is a planned
  file (another source batch, or a `<dest>`-as-source file being renamed).


<!-- blueprint:completion {"schemaVersion":2,"specBytes":11929,"specSha256":"931e82205b8f9b86fb7b1e286c73263ee7d2b61ddffa029c4a995f2bb93e239c","branch":"refs/heads/feature/consolidation-duplicate-detection","head":"ae08eb55938d70e08e7c455f0403dd2e89c3223d","baseRef":"refs/heads/main","baseCommit":"ae08eb55938d70e08e7c455f0403dd2e89c3223d","sourceTree":"ae4fedfc4675be93543bdcf4f16689cd530bb193","landing":"local-merge","absentOptional":[]} -->

## Try it now

Run or do:

```sh
mkdir -p /tmp/dup-demo/src /tmp/dup-demo/all
cp <任一張有 EXIF 的 photo.jpg> /tmp/dup-demo/src/photo.jpg
cp /tmp/dup-demo/src/photo.jpg /tmp/dup-demo/all/photo.jpg
uv run exif-renamer /tmp/dup-demo/src -o /tmp/dup-demo/all --copy --dry-run
```

Expected:

```
skipped (duplicate): /tmp/dup-demo/src/photo.jpg (same as /tmp/dup-demo/all/photo.jpg)
Summary: 0 would copy, 0 would rename, 0 unchanged, 0 skipped (missing metadata), 1 skipped (duplicate), 0 ignored, 0 errors
```

macOS 上路徑可能顯示為 `/private/tmp/...`。

This proves:

整併模式會跳過內容與 `<dest>` 既有檔完全相同的來源檔、在 Summary 計入 `skipped (duplicate)`，而且 dry-run 不會動到任何檔案。
