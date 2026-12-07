# Feature: Consolidation mode with move/copy and cross-device transfers

**From build-plan:** feature 6b
**Build attempt:** 1
**Branch:** feature/consolidation-mode-with-move-copy-and-cross-device-transfers
**Status:** verified

## Goal

Add `-o/--output <dest>` consolidation: flatten every source into one
destination folder with a single global `_NN` space that also respects the
files already in `<dest>`. Move by default, copy with `--copy`. Transfers never
overwrite, work across volumes through a temp file in `<dest>`, unlink a moved
source only after its copy is safely in place, stop the run on fatal I/O such
as a full disk, and log every completed `move` or `copy`.

## In scope

- **CLI options:** `-o/--output <dest>` and `--copy` (help "copy instead of
  move; requires -o"). Positional help becomes "source directories". All
  existing flags apply in both modes. Without `-o`, behavior, output, and
  summary wording stay exactly as today.
- **Preflight (extends `_preflight`, before scanning or any change, exit `2`
  through `parser.error`):** sources validated first, as today; then
  `--copy` without `-o` -> `--copy requires -o/--output`; then `<dest>` that
  exists but is not a directory (including a symlink to a file) ->
  `output is not a directory: <path>`; then `<dest>` that is or sits inside an
  application library -> the existing `refusing to rename inside application
  library: <library>` message. A missing `<dest>` is valid. `<dest>` is
  resolved with `Path.resolve()`.
- **Destination identity:** when `<dest>` exists, it is identified by
  `(st_dev, st_ino)`. A source with the same identity is "the destination
  source", and its spelling is used as the destination path so firmlink or
  symlink spellings cannot split one directory into two.
- **Scanning overlap:** `scan_sources` takes the destination identity and a
  walk from any other root never lists or enters that directory (it and its
  subtree are not scanned). When `<dest>` is itself a source, it is scanned as
  its own root as usual; under `-r` its subdirectories are scanned too and are
  consolidated into `<dest>` like any other source directory (decision; see
  handoff).
- **Destination names:** when `<dest>` exists and is not a source, its top
  level is listed once with `scan_directory` only for `existing_names`; its
  files are never planned, counted as ignored, or changed. A listing failure
  prints `error: <dest>: <message>` and exits `1` before any change.
- **Planning (`plan_consolidation` in `planner.py`):** groups are still built
  per source directory with the existing pairing and extension-collision rules
  (pairing never crosses directories). Slots are assigned once across all
  groups: occupied names are `<dest>`'s existing names minus the names of
  destination-source files being planned. A formatted source file keeps its
  `_NN` when it is free in `<dest>` (existing claim logic). Same-second order
  is sub-second, original filename, the representative's path relative to its
  own source root, then its absolute path as the final deterministic
  tie-break. Each member targets `<dest>/<name>`: a member already in `<dest>`
  becomes `rename` or `unchanged`, every other member becomes `move` (default)
  or `copy`. Missing-metadata and read-error files are skipped exactly as in
  place and stay where they are.
- **Execution order (real runs):** create `<dest>` (`mkdir(parents=True,
  exist_ok=True)`), then the rename log; either failure prints an error and
  exits `1` before any file changes. Then run destination-source renames with
  the existing `execute_renames`, so names they free are free before
  transfers start. Then run transfers in target-name order.
- **Transfers (`execute_transfers` in `executor.py`):** for each `move`/`copy`:
  - Source must be a regular file (not a symlink), else
    `source is missing or not a regular file`.
  - Target must not exist (`os.path.lexists`), else `target exists`; never
    overwrite.
  - `move`: try `os.rename(source, target)`. Only on `EXDEV`, fall back to the
    cross-device path below, then unlink the source after the target is in
    place. If that unlink fails, the row is logged as `copy` and reported as
    `error: <src> -> <target>: copied, but source not removed: <reason>`.
  - `copy`, and cross-device `move`: `shutil.copy2` to a hidden temp file in
    `<dest>` (`TEMP_PREFIX` + run token + counter + suffix, never an existing
    name), re-check the target, then `os.rename(temp, target)`. On any failure
    the temp file is removed and the source is untouched.
  - **Fatal I/O:** an `OSError` with `ENOSPC`, `EDQUOT`, or `EROFS` during a
    transfer removes the temp file, records that error, and stops all
    remaining transfers. The report adds
    `error: stopped after fatal I/O error; <n> transfers not attempted`.
  - Each completed transfer appends a `move` or `copy` log row (absolute
    paths) immediately; a log write failure after the transfer is reported
    like today's `renamed, but not logged` (`moved, but not logged` /
    `copied, but not logged`).
  - Source directories are never removed, even when emptied.
- **Reporting:** per-file lines labeled `[move]`, `[copy]`, or `[in-place]`
  (destination-source renames), with `, dry-run` appended on dry runs.
  Consolidation summary:
  `Summary: <n> moved, <n> renamed, <n> unchanged, <n> skipped (missing metadata), <n> ignored, <n> errors`
  (`copied` with `--copy`; `would move` / `would copy` / `would rename` on dry
  runs). Errors, skipped files, libraries, sidecar warnings, and the log path
  print as today. Exit codes keep current rules: `0` clean, `1` on any file,
  directory, read, transfer, or log error, `2` on invalid arguments.
- **Dry run:** plans against `<dest>`'s current names (none when it does not
  exist), creates nothing, writes no log.

## Out of scope

- Duplicate detection and duplicate-slot reuse (6c). Until 6c lands, rerunning
  `--copy` into the same `<dest>` copies the files again into new `_NN` slots.
- Moving or copying sidecars; they stay put and are reported as today.
- A free-space precheck; the fatal-I/O halt covers a full disk.
- Removing emptied source folders, or rolling back completed transfers after
  a halt.
- README and packaging (7).

## Build loop

`workflow.stepReview` is `feature`: implement all steps, then review the whole
feature once. `workflow.checkpointCommits` is `disabled`: no per-step commits;
`/complete` creates the single feature commit. Run `uv run pytest` after every
step; it must stay green.

## Build steps

- [x] 1. **Consolidation planner** - In `src/exif_renamer/planner.py`, widen
  `PlannedOperation.operation` to `"rename" | "unchanged" | "move" | "copy"`,
  make `_assign_slots` order groups by the representative's path relative to
  its own source root then its absolute path (in-place results unchanged),
  and add `plan_consolidation(directories: Sequence[tuple[Sequence[CaptureInfo],
  Path]], *, destination: Path, existing_names: Collection[str], transfer:
  Literal["move", "copy"]) -> DirectoryPlan`, where each tuple is one source
  directory's captures and its source root. `plan_directory` keeps its
  behavior. Done when `tests/test_planner.py` covers: two directories with the
  same capture second get `_00` and `_01` in one space, ordered by the rules
  above; a formatted name already in `<dest>` is never targeted; an
  unformatted foreign name in `<dest>` is never targeted; a formatted source
  file keeps its `_NN` when free and moves to the next slot when taken;
  pairing stays within a directory (RAW+JPG pair in one directory shares a
  slot, same stems in two directories do not pair); destination-source files
  become `rename`/`unchanged` while others become `move` or `copy`; skipped
  files are reported; and `uv run pytest` passes.

- [x] 2. **Destination exclusion in scanning** - In
  `src/exif_renamer/scan.py`, give `scan_tree` and `scan_sources` an optional
  `exclude: tuple[int, int] | None` identity. A walk never lists or descends
  into a non-root directory with that identity; a root with that identity is
  still scanned. Done when `tests/test_scan.py` covers: `<dest>` inside a
  recursive source is neither listed nor descended into (its media and its
  subdirectory's media absent); `<dest>` given as its own source under `-r`
  is scanned with its subdirectories; `exclude=None` keeps current results;
  and `uv run pytest` passes.

- [x] 3. **Transfer executor** - In `src/exif_renamer/executor.py`, add
  `execute_transfers(operations, log) -> TransferResult` implementing the
  Transfers contract above (`TransferResult` holds the completed operations,
  errors, and the number not attempted after a halt). Reuse `RenameError`,
  `TEMP_PREFIX`, and the log. Done when `tests/test_executor.py` covers: a
  same-device move (source gone, target present, `move` row); a copy (source
  kept, target content equal, mtime preserved, no temp file left, `copy`
  row); an `EXDEV` move (simulated by making `os.rename` raise `EXDEV` for the
  source) copies, preserves mtime, unlinks the source, logs `move`; a failed
  source unlink after a cross-device copy logs `copy` and reports the error;
  an existing target is never overwritten; a symlink or vanished source is an
  error; a `copy2` `ENOSPC` removes the temp file, leaves the source, and
  stops later transfers with the right not-attempted count; a non-fatal error
  continues with the next transfer; and `uv run pytest` passes.

- [x] 4. **CLI consolidation flow** - In `src/exif_renamer/cli.py`, add
  `-o/--output` and `--copy`, extend `_preflight`, resolve `<dest>` and its
  identity, pass the exclusion to `scan_sources`, list `<dest>` names, plan
  with `plan_consolidation`, and on real runs create `<dest>` and the log,
  run destination-source renames then transfers, and report with the labels
  and consolidation summary above. `run` gains `output: Path | None = None`
  and `copy: bool = False`; in-place runs keep their current output. Done
  when `tests/test_cli.py` covers: two sources moved into a new `<dest>` with
  one `_NN` space, the log holding `move` rows, and sources emptied but kept;
  `--copy` leaves sources intact and logs `copy` rows; `--dry-run` creates no
  `<dest>` and no log and prints `would move`; existing formatted and foreign
  files in `<dest>` are untouched and their names skipped; `<dest>` equal to a
  source renames its top level in place (`[in-place]`, `rename` rows) while
  other sources move in; `<dest>` inside a recursive source is not scanned;
  `--copy` without `-o`, an existing file as `-o`, and `-o` inside a library
  each exit `2` with nothing changed; an unwritable `<dest>` parent exits `1`
  with nothing moved; a fatal transfer error exits `1` with the not-attempted
  line; in-place output is unchanged; and `uv run pytest` passes.

- [x] 5. **CLI verification** - Run the CLI against a temporary sample tree
  per `coding-standards.md` CLI Verification, using real `exiftool` when it is
  installed: two sources into a new `<dest>` with `--dry-run`, then for real
  (move); a `--copy` run into another `<dest>`; a run with `<dest>` equal to
  one source; and `--copy` without `-o`. When a second volume is available
  (for example a disk image mounted with `hdiutil`), also move across volumes;
  otherwise say so and rely on the step 3 `EXDEV` test. Done when the observed
  commands, output, and exit codes match the contract and are recorded in this
  step; if `exiftool` is not installed, say so and rely on the step 4 tests.
  Evidence (real `exiftool` 13 at `/opt/homebrew/bin/exiftool`, scratch tree
  with `day1/IMG_1.JPG` and `day2/IMG_1.JPG` at `2024:05:03 14:30:25`,
  `day2/IMG_2.JPG` at `14:30:26`, `HOME` pointed at scratch for the log):
  - `day1 day2 -o all --dry-run`: 3 `[move, dry-run]` lines (`_00`, `_01`,
    `143026_00`), `Summary: 3 would move, 0 would rename, 0 unchanged, 0
    skipped (missing metadata), 0 ignored, 0 errors`, exit 0, `all` not
    created.
  - Same, real: 3 `[move]` lines, `Summary: 3 moved, 0 renamed, ...`, exit 0;
    `all` holds the 3 files, `day1` and `day2` kept and empty, log has 3
    `move` rows.
  - `c1 c2 -o copies --copy`: 3 `[copy]` lines, `Summary: 3 copied, ...`,
    exit 0, sources intact.
  - `e1 e2 -o e2`: `[move] e1/IMG_1.JPG -> e2/2024-05-03_143025_00.jpg` and
    `[in-place] e2/IMG_2.JPG -> e2/2024-05-03_143026_00.jpg`, `Summary: 1
    moved, 1 renamed, ...`, exit 0.
  - `c1 --copy`: `exif-renamer: error: --copy requires -o/--output`, exit 2.
  - Cross-volume: an 8 MB APFS disk image mounted with `hdiutil` (`/dev/disk5s1`
    vs scratch on `/dev/disk3s1`); `x1 -o <volume>/all` moved `IMG_1.JPG` with
    mtime `2020-01-01 12:00:00` preserved, source removed, no temp file left,
    exit 0. Image detached afterwards.

- [x] 6. **Repair F-01: destination files keep their exact names** - In
  `src/exif_renamer/planner.py`, when two groups both hold an exact claim on
  the same `_NN`, the group already in the destination claims first (pass the
  destination to `_assign_slots`; for in-place plans every group is in it, so
  results do not change). Done when `tests/test_planner.py` covers a
  destination-source file `2026-05-03_143025_00.jpg` kept `unchanged` while a
  same-named file from another source whose path sorts first moves to `_01`;
  F-01 is marked `fixed`; and `uv run pytest` passes.

- [x] 7. **Repair F-02: cover consolidation error paths** - Tests only. In
  `tests/test_executor.py`, make the log write fail after a move and after a
  copy, asserting the file is at its target, the operation counts as
  transferred, and the error says `moved, but not logged` / `copied, but not
  logged`. In `tests/test_cli.py`, an existing `<dest>` that cannot be listed
  (`chmod 0o300`, skipped as root) exits `1` with `error: <dest>: ...`,
  sources untouched, and no log. Done when those tests pass, F-02 is marked
  `fixed`, and `uv run pytest` passes.

- [x] 8. **Repair F-03: destination spelling from scanned sources** - In
  `src/exif_renamer/cli.py`, take the destination's spelling from the kept
  `SourceTree.root` whose identity matches `<dest>` (after `scan_sources`),
  not from the raw argument list, so the scanned files' parent always equals
  the destination when `<dest>` is a source. Done when `tests/test_cli.py`
  covers `-o` given as the firmlink alias of a source, and the same source
  given twice with the deeper firmlink spelling first, each keeping an exact
  `_00.jpg` `unchanged` with no `move` of it; F-03 is marked `fixed`; and
  `uv run pytest` passes with these tests run, not skipped, on macOS.

- [x] 9. **Flush copies before they count** - In
  `src/exif_renamer/executor.py`, for `copy` and cross-device `move`, flush
  the temp file's data to stable storage after `shutil.copy2` and before it
  takes the target name, then flush the destination directory after the
  rename; a moved source is unlinked only after both flushes succeed. Flush
  uses `fcntl.F_FULLFSYNC` (macOS `fsync` stops at the drive cache), falling
  back to `os.fsync` where it is unavailable or rejected. A failed file flush
  is an ordinary transfer error (temp removed, source untouched; `ENOSPC`,
  `EDQUOT`, `EROFS` still halt). A failed directory flush keeps the source:
  a move reports `copied, but source not removed: not flushed to disk: ...`
  and logs `copy`; a copy counts as copied, logs `copy`, and reports
  `copied, but not flushed to disk: ...`. Same-device `os.rename` moves need
  no flush. Done when `tests/test_executor.py` covers: a copy and a
  cross-device move flush the temp file before the rename and the
  destination directory before any unlink (recorded call order); a failed
  file flush removes the temp file and leaves the source; a failed directory
  flush keeps a moved source with a `copy` row and the message above; and
  `uv run pytest` passes.
  Evidence: on an 8 MB APFS disk image mounted with `hdiutil`, `x1 -o
  <volume>/all` moved `IMG_1.JPG` across volumes (mtime `2020-01-01 12:00:00`
  kept, source removed, exit 0) and `c -o <volume>/copies --copy` copied it
  (source kept, exit 0), both through the real `F_FULLFSYNC` path.

- [x] 10. **Repair F-04: locked files and the flush fallback** - In
  `src/exif_renamer/executor.py`, after `shutil.copy2` clear the temp file's
  BSD flags (such as Finder's `uchg` lock) and remember them; on any failure
  clear them again before removing the temp file, so no temp file is ever
  left behind. After the rename, put the remembered flags back on the target
  (user decision: a locked original stays locked at its destination), then
  flush the destination directory. If restoring the flags fails, the file is
  already in place: a copy counts as copied and reports `copied, but flags
  not restored: ...`; a move keeps its source, logs `copy`, and reports
  `copied, but source not removed: flags not restored: ...`. A locked source
  still cannot be unlinked or renamed, so a cross-device move of one reports
  `copied, but source not removed` and a same-device move reports the rename
  error, both with the source kept. `_flush` falls back to `os.fsync` only
  when `F_FULLFSYNC` is missing or fails with `ENOTSUP`, `EOPNOTSUPP`,
  `EINVAL`, or `ENOTTY`; any other error, such as `EIO`, is a failed flush.
  Done when `tests/test_executor.py` covers (on macOS, skipped where
  `os.chflags` or `UF_IMMUTABLE` is unavailable): a locked file copies with
  the lock on the target and no temp file left; a locked copy whose target
  appears during the copy leaves no temp file; a cross-device move of a
  locked file keeps the source with a `copy` row; a failed flag restore is
  reported as above; `_flush` uses `os.fsync` on `ENOTSUP` and raises on
  `EIO` without calling it; F-04 is marked `fixed`; and `uv run pytest`
  passes.
  Evidence (real `exiftool`, scratch): with `chflags uchg lk/IMG_1.JPG`,
  `lk -o lkout --copy` printed `[copy] ... -> lkout/2024-05-03_143025_00.jpg`,
  `1 copied ... 0 errors`, exit 0; `ls -laO` showed `uchg` on both the source
  and the target and no `.exif-renamer-tmp-*` left. A same-device move of a
  locked file reported `[Errno 1] Operation not permitted`, exit 1, source
  kept, nothing written to the destination.

- [x] 11. **Sync copies through their own descriptor** - Testing against
  the user's SMB NAS (`smbfs`) showed every copy into it failing with
  `[Errno 13] Permission denied`: SMB rejects `F_FULLFSYNC` on a file opened
  read-only (`EACCES`), accepts it on one opened for writing, and rejects it
  on directories with `ENOTSUP` (already handled by the `os.fsync`
  fallback). Reopening the temp file read-write is not enough, because
  `copy2` copies a read-only source mode (`0444`) onto it. In
  `src/exif_renamer/executor.py`, replace `shutil.copy2` with
  `_copy_synced`: create the temp file exclusively (`"xb"`), copy the data
  with `shutil.copyfileobj`, sync it through that write descriptor, close it,
  then apply `shutil.copystat` (mode, times, flags). `_sync(fd)` holds the
  `F_FULLFSYNC`-then-`fsync` rule from step 10, and `_flush_directory`
  opens directories read-only. Flag clearing and restoring from step 10
  follow `copystat`. Done when `tests/test_executor.py` covers the sync order
  (file sync, rename, directory sync, unlink), a read-only source copied with
  its mode, a copy succeeding under simulated SMB behavior (`EACCES` on a
  read-only descriptor, `ENOTSUP` on a directory), `_copy_synced` keeping
  mtime and never replacing an existing temp; a real `--copy` and a
  cross-device move of sample files into a test folder on the NAS succeed
  with mtime kept and no temp file left; and `uv run pytest` passes.
  Evidence: before the change, `csrc -o <NAS>/copies --copy` failed all
  three files with `[Errno 13] Permission denied` (no temp left, sources
  kept). After it, on `//jamie@NAS918._smb._tcp.local/jamie` (`smbfs`):
  `csrc -o <NAS>/exif-renamer-test-20261207/copies --copy` printed `3
  copied ... 0 errors`, exit 0, sources kept; `back -o <NAS>/.../moved`
  printed `3 moved ... 0 errors`, exit 0, local sources removed; both kept
  mtime `2020-01-01 12:00:00` with no `.exif-renamer-tmp-*` left. Moving the
  samples from the NAS back to local also succeeded (`3 moved`, exit 0). A
  local `--copy` of a `0444` file exited 0 with `0444` on the target.

- [x] 12. **Repair F-05: clean up only this run's temp file** - In
  `src/exif_renamer/executor.py`, when `_copy_synced` cannot create the temp
  file because the name was taken between the `lexists` check and the
  exclusive open (`FileExistsError`), `copy_into_place` re-raises without
  clearing flags on or unlinking that file; every other failure still clears
  and removes the temp file it created. Done when `tests/test_executor.py`
  covers, through `execute_transfers`, a temp name taken by another file:
  the transfer reports `File exists`, that file keeps its content, the
  source is untouched, and nothing is logged; F-05 is marked `fixed`; and
  `uv run pytest` passes.

- [x] 13. **Repair F-06: track whether this run created the temp file** -
  Step 12 judged ownership by exception type, which still unlinked a temp
  name this run never created (for example when the source cannot be
  opened) and would skip removing this run's own temp file if a rename ever
  failed with `EEXIST`. In `src/exif_renamer/executor.py`, `copy_into_place`
  opens the source, then creates the temp file exclusively, and sets
  `created` only once that succeeds; cleanup clears flags and unlinks only
  when `created` is set, whatever the error. `_copy_synced` becomes
  `_write_synced(reader, writer)` (copy and sync through the write
  descriptor), with `copystat` called by `copy_into_place`; the step 12
  `FileExistsError` clause is removed. Done when `tests/test_executor.py`
  covers, through `execute_transfers`: an unreadable source with the temp
  name taken by another file leaves that file intact; a rename of this run's
  temp failing with `EEXIST` or `EIO` removes the temp; the step 12 test
  still passes; F-06 is marked `fixed`; and `uv run pytest` passes.
  Evidence: both new tests fail on the step 12 code. A local `src ro -o out
  --copy` with a `0444` source printed `4 copied ... 0 errors`, exit 0, with
  `0444` kept; `src -o <NAS>/exif-renamer-test-20261207/f06 --copy` printed
  `3 copied ... 0 errors`, exit 0, with no temp file left.

## Files / areas

- `src/exif_renamer/planner.py` - operation literal, slot ordering,
  `plan_consolidation`
- `src/exif_renamer/scan.py` - destination exclusion in `scan_tree` and
  `scan_sources`
- `src/exif_renamer/executor.py` - `execute_transfers`, `TransferResult`
- `src/exif_renamer/cli.py` - options, preflight, consolidation `run` path,
  labels, summary
- `tests/test_planner.py`, `tests/test_scan.py`, `tests/test_executor.py`,
  `tests/test_cli.py`

## Data / contracts

- CLI: `exif-renamer directory [directory ...] [-o DEST] [--copy] [-r]
  [--dry-run] [--assume-video-local] [--fallback-mtime]`.
- `PlannedOperation.operation`: `rename | unchanged | move | copy`. All
  targets of one consolidation plan are distinct names in `<dest>`.
- Rename log CSV is unchanged in shape (`operation, source, target`, absolute
  paths, one row per completed operation); new `operation` values `move` and
  `copy`.
- Temp files: hidden `.exif-renamer-tmp-<token>-<n><suffix>` in `<dest>`,
  removed on failure; scanning already ignores hidden names.
- Fatal errnos: `ENOSPC`, `EDQUOT`, `EROFS`.
- In-memory only; no new persisted data besides log rows.

## Testing

Unit tests with `tmp_path` trees and the existing `FakeReader`. Cross-device
moves and fatal I/O are simulated with `monkeypatch` (`os.rename` raising
`EXDEV` for a chosen source, `shutil.copy2` raising `ENOSPC`); timestamp
preservation is asserted with `os.stat(...).st_mtime_ns`. Real cross-volume
behavior is checked only in step 5 and only if a second volume is available;
the review must not claim it otherwise.

## Notes for the AI

- Never overwrite: check `lexists` immediately before each final
  `os.rename`, and never unlink a source until its target exists under the
  final name.
- `os.rename` replaces an existing target on POSIX, so the `lexists` re-check
  after `copy2` matters; keep the same check-then-rename pattern the in-place
  executor uses.
- Keep `plan_directory`, `execute_renames`, and the in-place report
  unchanged in behavior; existing tests are the guard.
- Keep planning and execution free of CLI concerns so a later GUI can reuse
  them.
- Halt only on the listed fatal errnos; other per-file errors are recorded
  and the run continues.
- Leave duplicate detection to 6c, but keep `plan_consolidation` the single
  place slots are assigned so 6c can skip files before slot allocation.


<!-- blueprint:completion {"schemaVersion":2,"specBytes":24838,"specSha256":"fb7d75dcef2e2ffecb7341568201fd0b5cd761384bd949a950913f1a2c4cab0f","branch":"refs/heads/feature/consolidation-mode-with-move-copy-and-cross-device-transfers","head":"b72fa7678f88fb4df7057d53584557fc1dc934f1","baseRef":"refs/heads/main","baseCommit":"6dfe356058c72e55563265dd4264c131e35f3c36","sourceTree":"4f696c8dcd299273d834b1e1a36bd59c366cb57f","landing":"local-merge","absentOptional":[]} -->

## Findings

### 6b/F-01 [P3] closed - Correctly named destination-source file is displaced by a same-named incoming file

**File:** src/exif_renamer/planner.py:190
**Found:** 2026-12-06 by /audit (scope: current; lens: quality) - independent review
**Why it matters:** When `<dest>` is also a source, its own planned names are
removed from `occupied`, so an incoming file with the same exact formatted name
from another source whose path sorts first claims the slot, and the file that
was already correctly named in `<dest>` is renamed to the next `_NN`. Verified
with a planner probe (`/photos/a/2026-05-03_143025_00.jpg` moves to `_00`,
`/photos/b/2026-05-03_143025_00.jpg` in dest is renamed to `_01`) and a real CLI
run (`s1/a s1/b -r -o s1/b`: `[in-place] b/..._00.jpg -> b/..._01.jpg`). No data
is lost (renames run before transfers and every step re-checks the target), but
already-canonical files in `<dest>` churn, unlike the non-source `<dest>` case
where the existing name is kept. The spec's ordering rule allows this, so it is
a consistency follow-up, not a contract break.
**Suggested fix:** In claim order, prefer exact members already in
`<dest>` before other exact members (for example, a `rep.path.parent !=
destination` key ahead of `order(g)`), with a planner test. Changes shipped
ordering, so it needs an explicit user decision; alternatively leave it to 6c's
duplicate handling. Nothing would need deleting.
**Resolution:** Fixed in build step 6: `_assign_slots` now takes the destination and, among exact claims, lets a group already in it claim first (`src/exif_renamer/planner.py`). In-place plans are unaffected because every group is in the destination. Covered by `test_destination_file_keeps_its_exact_name_over_an_incoming_one`, and a real CLI run of `a b -o b` with the same exact name in both kept `b/..._00.jpg` unchanged and moved `a`'s file to `_01`. Closed 2026-12-06 by independent review: `_assign_slots` (planner.py:193-199) sorts exact claims with `path.parent != destination` ahead of `order(g)`, which is constant for in-place plans; the planner test passes, and a scratch CLI run of `a z -r -o z` with `_00.jpg` in `a`, `z`, and `z/sub` kept `z/..._00.jpg` unchanged and moved the others to `_01`/`_02`; a rerun was all `unchanged`. No new defect found in the repair.

### 6b/F-02 [P3] closed - Two spec'd consolidation error paths have no tests

**File:** tests/test_executor.py, tests/test_cli.py
**Found:** 2026-12-06 by /audit (scope: current; lens: tests) - independent review
**Why it matters:** The contract's `moved, but not logged` / `copied, but not
logged` report after a successful transfer (src/exif_renamer/executor.py:288)
and the `error: <dest>: <message>` exit `1` when an existing `<dest>` cannot be
listed (src/exif_renamer/cli.py:222) are implemented but not covered; `grep`
finds only the in-place `renamed, but not logged` tests. A scratch CLI run with
an unreadable `<dest>` confirmed the current behavior is correct (exit 1,
nothing moved, no log), so this is a regression-guard gap, not a defect.
**Suggested fix:** Add an executor test that makes `RenameLog.append` raise
`RenameLogError` after a move and after a copy, and a CLI test with a
`chmod 0o300` existing `<dest>` asserting exit `1`, the error line, and
untouched sources.
**Resolution:** Fixed in build step 7 (tests only): `test_log_failure_after_transfer_keeps_file_and_reports_error` covers `moved, but not logged` and `copied, but not logged`, and `test_unlistable_destination_exits_one_with_nothing_moved` covers exit 1 with `error: <dest>: Permission denied`, sources untouched, and no log. `uv run pytest`: 250 passed. Closed 2026-12-06 by independent review: both tests exist and pass (250 passed), assert the file at its target, the op counted as transferred, the exact error text, exit 1, untouched sources, and no log; the chmod is restored in `finally`.

### 6b/F-03 [P3] closed - Same source given twice by firmlink spellings splits the destination

**File:** src/exif_renamer/cli.py:164
**Found:** 2026-12-06 by /audit (scope: current; lens: quality, tests) - independent review
**Why it matters:** `_destination` borrows the spelling of the first root in
argument order whose identity matches `<dest>`, but `scan_sources` keeps the
shallowest spelling and drops the other. When the same directory is passed
twice (deep firmlink spelling first), the scanned files' parent never equals
the chosen destination path, so files already in `<dest>` are planned as
`move` and their own names stay occupied: an already exact
`2024-05-03_143025_00.jpg` is moved to `_01`. Reproduced in scratch with
`exif-renamer /System/Volumes/Data<S>/A/a <S>/A/a -o <S>/A/a`
(`[move] .../a/..._00.jpg -> /System/Volumes/Data/.../a/..._01.jpg`,
`2 moved, 0 unchanged`); the reverse argument order gives `1 unchanged`. This
breaks the spec's "spellings cannot split one directory into two" rule, but
the input is contrived and nothing is overwritten or lost (each move is a
same-directory rename to a free name). Separately, no test covers the
destination-identity spelling at all (`-o` given as a symlink or firmlink
alias of a source), though a scratch run confirmed the single-spelling case
works.
**Suggested fix:** Pick the destination spelling from the scanned `sources`
(the surviving `SourceTree.root` whose identity matches) instead of the raw
`roots`, and add CLI tests for `-o` as a firmlink alias of a source (using the
existing `firmlink_of` fixture) and for the same source passed under two
spellings. Nothing would need deleting.
**Resolution:** Fixed in build step 8: `_destination` now runs after `scan_sources` and takes the spelling of the kept `SourceTree.root` matching `<dest>`'s identity, so scanned destination files always share the destination path. Covered by `test_destination_spelled_by_firmlink_keeps_exact_name` (`-o` as a firmlink alias, and the same source given twice with the deeper spelling first); the second case failed on the previous code and both run, not skipped, on macOS. `uv run pytest`: 252 passed. Awaiting re-review. Closed 2026-12-06 by independent review: `_destination` (src/exif_renamer/cli.py:164-172) now runs after `scan_sources` and returns the kept `SourceTree.root` whose identity matches `<dest>`, so scanned destination files share the destination path. `test_destination_spelled_by_firmlink_keeps_exact_name` passes in both cases and is not skipped on this macOS host (`pytest -rs` reports no skips). Scratch CLI runs with real exiftool: the original repro `/System/Volumes/Data<S>/t1/a <S>/t1/a <S>/t1/other -o <S>/t1/a` now gives `1 moved, 0 renamed, 1 unchanged` with `_00.jpg` kept; `-o` as firmlink alias, case-variant `-o`, symlink `-o`, and an ancestor alias under `-r` with `<dest>` given in either the shallow or the firmlink spelling all kept the exact `_00.jpg` unchanged and moved others to free slots. No new defect found in the repair.

### 6b/F-04 [P2] closed - Copying a Finder-locked file leaves a locked temp file in the destination

**File:** src/exif_renamer/executor.py:256
**Found:** 2026-12-06 by /audit (scope: current; lens: quality, tests) - independent review
**Why it matters:** `copy_into_place` uses `shutil.copy2(..., follow_symlinks=False)`, which also copies the source's BSD file flags. For a source with the `uchg` (Finder "Locked") flag, the temp file is created locked, so `os.rename(temp, target)` fails with `EPERM`, and the cleanup `os.unlink(temp)` also fails with `EPERM` and is suppressed (executor.py:261-264). This breaks the spec's Transfers rule "On any failure the temp file is removed": a hidden, locked, full-size `.exif-renamer-tmp-*` copy stays in `<dest>`, the error line does not mention it, and every rerun adds another. Applies to `--copy` and to cross-device moves. No data is lost: the source is untouched and nothing is overwritten. Reproduced in scratch with real exiftool: `chflags uchg lk/IMG_1.JPG`, then `exif-renamer lk -o lkout --copy` reported `[Errno 1] Operation not permitted: '.../.exif-renamer-tmp-<token>-1.JPG' -> '.../2024-05-03_143025_00.jpg'`, exit 1, and `ls -laO lkout` showed `uchg ... .exif-renamer-tmp-<token>-1.JPG` left behind. No test covers a temp file that cannot be renamed or removed.
**Suggested fix:** Clear the copied flags on the temp file before it takes the target name (for example `os.chflags(temp, 0)` after `copy2` where `os.chflags` exists), or at least clear them before the cleanup `unlink`, and add an executor test with a `uchg` source on macOS. Whether a locked source's lock should be reapplied to the target is a user decision. Nothing needs deleting.
**Resolution:** Fixed in build step 10: `copy_into_place` clears the temp file's BSD flags right after `copy2` (and again before the cleanup `unlink`), then puts them back on the target after the rename (user decision: a locked original stays locked); a failed restore is reported and keeps a moved source. Covered by four new macOS tests (locked copy keeps its lock with no temp left; a race during a locked copy leaves no temp; a cross-device move of a locked file keeps the source; a failed flag restore is reported), which fail on the previous code. A real CLI `--copy` of a `uchg` file exited 0 with the lock on the target and no temp file. Also narrowed the `F_FULLFSYNC` fallback to unsupported-operation errors. `uv run pytest`: 267 passed. Awaiting re-review. Closed 2026-12-06 by independent review: `copy_into_place` (src/exif_renamer/executor.py:262-296) clears the temp file's flags right after `copy2`, clears them again before the cleanup `unlink` on any failure (including `BaseException`), restores them on the target after the rename, and only then flushes the directory; `move_into_place` unlinks the source only when no post-rename step failed. The four `needs_flags` tests and the three `_flush` fallback tests run and pass on this macOS host (267 passed, no skips). Scratch CLI runs with real exiftool: the original repro (`chflags uchg lk2/IMG_1.JPG`, `lk2 -o lk2out --copy`) exited 0 with `uchg` on source and target and no `.exif-renamer-tmp-*` left; a locked `--copy` onto an exFAT disk image kept the lock with no temp left; a cross-device move of a locked file onto a FAT32 image reported `copied, but source not removed: [Errno 1] ...`, logged `copy`, kept the source, and locked the target; a same-device move of a locked file reported the rename error with the source kept and nothing written. No new defect found in the repair.

### 6b/F-05 [P3] closed - Temp cleanup can delete a file this run did not create

**File:** src/exif_renamer/executor.py:298
**Found:** 2026-12-07 by /audit (scope: current; lens: quality, tests) - independent review
**Why it matters:** `copy_into_place` cleans up with `os.unlink(temp)` on any
failure, including the `FileExistsError` that `_copy_synced` raises when
`temp.open("xb")` finds the name already taken. The exclusive create correctly
refuses to replace that file, but the cleanup then deletes it, so a file that
appeared at the temp name between `temp_path`'s `lexists` check and the open is
removed (after its flags are cleared). Reproduced with a probe that pointed
`temp_path` at an existing `.exif-renamer-tmp-other-1.JPG` holding "theirs":
`execute_transfers` reported `[Errno 17] File exists` and the file was gone.
Reachability is very low (the name carries the tool's hidden prefix and a
random per-run token, and only a concurrent writer in that window can hit it),
so this is a consistency gap in the never-touch-foreign-files rule, not a
practical data-loss path. `test_synced_copy_never_replaces_an_existing_temp`
calls `_copy_synced` directly, so it does not cover the cleanup in
`copy_into_place`.
**Suggested fix:** Only clean up a temp file this run created: for example,
let `_copy_synced` remove its own temp on failure after a successful `"xb"`
open, or have `copy_into_place` skip the unlink when the error is
`FileExistsError` from the create. Add an executor test through
`execute_transfers` with a pre-existing temp name. Nothing needs deleting.
**Resolution:** Fixed in build step 12: `copy_into_place` re-raises `FileExistsError` from `_copy_synced` without clearing flags on or unlinking the existing file; other failures still clear and remove the temp file this run created. Covered by `test_temp_name_taken_by_another_file_is_left_alone`, which drives `execute_transfers` with the temp name taken and fails on the previous code. `uv run pytest`: 271 passed. Awaiting re-review. Closed 2026-12-07 by independent review: `copy_into_place` (src/exif_renamer/executor.py:298-301) re-raises `FileExistsError` from the exclusive `"xb"` create before the cleanup branch, so a file already at the temp name is neither unflagged nor unlinked. `test_temp_name_taken_by_another_file_is_left_alone` drives `execute_transfers`, passes (271 passed, no skips), and asserts the error, the other file's content, the untouched source, and no log row. The original reproduction (temp name pointed at an existing `.exif-renamer-tmp-other-1.JPG`, readable source) now keeps that file. The repair introduced no new defect; a sibling path where the temp is never created for another reason is tracked separately as F-06.

### 6b/F-06 [P3] closed - Temp cleanup still unlinks the temp name when this run never created it

**File:** src/exif_renamer/executor.py:237
**Found:** 2026-12-07 by /audit (scope: current; lens: quality, tests) - independent review
**Why it matters:** `_copy_synced` opens the source before the exclusive
`temp.open("xb")`, and `copy_into_place` treats every non-`FileExistsError`
failure as "this run created the temp". When the source cannot be opened
(for example a `chmod 000` photo, `EACCES`) or the temp create fails with
another errno, the cleanup still clears flags on and unlinks whatever is at
the temp name. Reproduced with the same probe style as F-05: `temp_path`
pointed at an existing `.exif-renamer-tmp-other-1.JPG` holding "not ours",
source `chmod 0`; `execute_transfers` reported `[Errno 13] Permission denied`
and the other file was deleted. Reachability matches F-05 (a concurrent writer
must create that exact hidden, random-token name in the window after the
`lexists` check), so this is a consistency gap in spec step 12's "clean up only
this run's temp file", not a practical data-loss path. Separately unverified:
the broad `except FileExistsError` would also skip cleanup if a later step (for
example `os.rename` on a file system that reports `EEXIST` for an existing
target) raised it after the temp was created.
**Suggested fix:** Tie cleanup to creation rather than to the exception type:
for example, have `_copy_synced` open the temp first and remove its own temp on
any failure after a successful `"xb"` open (or return a created flag), and let
`copy_into_place` clean up only after creation. Add an executor test with an
unreadable source and a taken temp name. Nothing needs deleting.
**Resolution:** Fixed in build step 13: `copy_into_place` opens the source, creates the temp file exclusively, and sets `created` only after that succeeds; cleanup clears flags and unlinks only when `created` is set, so ownership no longer depends on the exception type (the step 12 `FileExistsError` clause is gone). Covered by `test_unreadable_source_leaves_a_taken_temp_name_alone` and `test_failed_rename_removes_this_runs_temp` (`EEXIST` and `EIO`), both failing on the previous code; the F-05 test still passes. `uv run pytest`: 273 passed. Awaiting re-review. Closed 2026-12-07 by independent review: `copy_into_place` (src/exif_renamer/executor.py:289-308) opens the source, then creates the temp with `"xb"`, sets `created` as the first statement inside that `with`, and clears flags and unlinks only when `created` is set, under `except BaseException`. The step 12 `FileExistsError` clause is gone. `uv run pytest` gives 273 passed with no skips, including `test_unreadable_source_leaves_a_taken_temp_name_alone`, `test_failed_rename_removes_this_runs_temp` (`EEXIST`, `EIO`), and the F-05 test. An independent probe through `execute_transfers` gave these results. The original repro (temp name pointed at an existing `.exif-renamer-tmp-other-1.JPG`, source `chmod 0`) reported `[Errno 13]` and kept "not ours". A readable source with the taken name reported `[Errno 17]` and kept the file. A temp rename failing with `EEXIST`, `EIO`, or `ENOSPC`, a `copystat` failure, and a `_sync` failure in a cross-device move each left no temp file, and the source stayed in place. The repair introduced no new defect.

## Independent review

**Status:** passed
**Target commit:** b72fa7678f88fb4df7057d53584557fc1dc934f1
**Base commit:** 6dfe356058c72e55563265dd4264c131e35f3c36
**Base ref:** main
**Spec hash:** fb7d75dcef2e2ffecb7341568201fd0b5cd761384bd949a950913f1a2c4cab0f
**Prepared by:** claude
**Builder model:** claude-opus-5-5
**Requested reviewer:** claude
**Requested model:** claude-opus-5-5
**Requested execution:** automatic
**Requested at:** 2026-12-07T00:20:01Z
**Workflow:** regular
**Check required:** no
**Reviewer adapter:** claude
**Reviewer model:** claude-opus-5-5
**Reviewer context:** fresh subagent
**Actual execution:** automatic
**Reviewed at:** 2026-12-07T00:23:30Z
**Scope:** current
**Lenses:** quality, security, performance, tests
**Verdict:** passed
**Check result:** not-required

### Commands

- `git rev-parse HEAD`, `git merge-base main HEAD`, `shasum -a 256 blueprint/context/current-feature.md`, `git status --short`: pass (all four values match the request; only review.md and findings.md differ)
- `uv run pytest -q -rs`: pass (273 passed, no skips)
- `uv run exif-renamer ...` against scratch data with real exiftool 13 and `HOME` set to scratch: pass (results under Evidence)
- `uv run python` probes that drive `execute_transfers` with monkeypatched failures: pass
- Lint, format, and typecheck: unavailable (none configured)

### Evidence

- Reviewed the full `6dfe356..b72fa76` delta from scratch: planner.py, scan.py, executor.py, cli.py, and the four test modules, checked against spec steps 1-13.
- `a1 a2 -o all --dry-run` printed 3 `[move, dry-run]` lines (`_00`, `_01`, `143026_00`) with exit 0 and created no `all`. The real run gave `3 moved`, 3 `move` log rows, and kept both sources (now empty).
- `e1 e2 -o ./e2/../e2` gave `1 moved, 2 renamed` with `[in-place]` labels. `r -r -o r/out` with an exact `_00.jpg` already in `r/out` left it untouched and moved the other files to `_01` and `143026_00`. `r/out` was not scanned.
- Preflight: `--copy` without `-o` and `-o <file>` each exited 2 with the spec messages.
- On a scratch 16 MB APFS image (`/dev/disk5s1`, detached afterwards), a `--copy` of a `uchg` source, a `0444` source, and a normal source gave `3 copied` with exit 0. The target kept `uchg`, mode `0444`, and mtime 2020-01-01, and no temp file was left. A cross-volume move gave `2 moved, 1 errors`: the locked source got `copied, but source not removed: [Errno 1]` and a `copy` log row, with the source kept and the target locked.
- On the same image, filled to about 4.4 MB free, a `--copy` of four 3 MB files copied one, reported `[Errno 28]` and `stopped after fatal I/O error; 2 transfers not attempted`, exited 1, left no temp file, and kept all sources.
- Executor probes: F-06's repro and a taken temp name both kept the other file. Temp rename failures (`EEXIST`, `EIO`, `ENOSPC`), a `copystat` failure, and a `_sync` failure in a cross-device move each removed this run's temp and kept the source. A failed flag restore on a cross-device move reported `copied, but source not removed: flags not restored`, logged `copy`, kept the source, and preserved the target's mtime.
- The SMB behavior relies on the builder's recorded evidence in spec step 11 and `test_copy_succeeds_where_full_fsync_behaves_like_smb`.

### Findings

- None new. F-06 closed after re-review. F-01 to F-05 stay closed.

### Remaining risk

- Lint, format, and typecheck commands are unavailable (none configured).
- The final `lexists` check before `os.rename` leaves a small race in which a file created at the target by another process in that window would be replaced. The spec accepts this pattern, and no exclusive rename such as `renamex_np(RENAME_EXCL)` is used.
- Not verified: whether metadata applied after the data sync (mtime, mode, and flags from `copystat`) survives a power loss once the directory is synced and the source unlinked. Data durability is covered; metadata durability depends on the file system.
- Real SMB behavior was not re-run in this review. It relies on the builder's recorded NAS evidence and on monkeypatched tests.
- Sources carrying flags that cannot be set (for example HFS-compressed or dataless files) were not exercised, because `ditto --hfsCompression` did not produce a compressed file here. Such a copy would fail through `copystat` and clean up its temp, as the `copystat` failure probe showed.

## Try it now

Run or do:

```
uv run exif-renamer <你的照片資料夾> -o /tmp/consolidated --dry-run
```

Expected:

每個有拍攝時間的檔案各一行 `[move, dry-run] <原路徑> -> /tmp/consolidated/YYYY-MM-DD_HHMMSS_NN.<ext>`，最後一行是 `Summary: N would move, 0 would rename, ...`，結束碼 0。`/tmp/consolidated` 不會被建立，原資料夾也不會有任何變動。

This proves:

整併模式會用同一套 `_NN` 編號規劃所有來源的目標檔名，而且 dry-run 不會建立目的地，也不會改動任何檔案。
