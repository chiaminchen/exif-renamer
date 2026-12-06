# Feature: Multi-folder in-place input and preflight validation

**From build-plan:** feature 6a
**Build attempt:** 1
**Branch:** feature/multi-folder-in-place-input-and-preflight-validation
**Status:** verified

## Goal

Let `exif-renamer <dir> [<dir> ...]` rename several source directories in place
in one run, with `_NN` sequences still scoped per directory. Validate every
source before any file changes, canonicalize sources with `Path.resolve()`, and
deduplicate overlapping inputs so no directory is scanned or planned twice,
including nested sources under `-r`.

## In scope

- Positional `directory` becomes one or more directories (`nargs="+"`). All
  existing flags (`-r`, `--dry-run`, `--assume-video-local`,
  `--fallback-mtime`) apply to every source.
- **Preflight (in `main`, before scanning or any file change):** every source,
  in argument order, must be an existing directory and must not be or sit
  inside an application library package (`library_containing`). The first
  invalid source stops the run through `parser.error` with the existing
  messages (`not a directory: <path>`, `refusing to rename inside application
  library: <library>`), exit code `2`, and nothing scanned or renamed.
- **Canonicalization:** each source is resolved with `Path.resolve()`. Printed
  operation paths, log rows, and errors use the resolved paths. (Today `run`
  uses `Path.absolute()`; resolving changes output only when a source is given
  through a symlink or with `..`.)
- **Deduplication:** a directory is identified by `(st_dev, st_ino)`, so the
  same directory given twice, through a symlink, or with different letter case
  on case-insensitive APFS is processed once.
  - Sources are processed in order of path depth (number of parts), then path,
    so every ancestor source is scanned before its descendants.
  - A source whose identity was already listed by an earlier source's scan is
    skipped silently. Under `-r` this drops a nested source that its ancestor's
    walk already covered. A nested source the walk did not reach (for example
    under a hidden directory such as `trip/.private/day1`) is still scanned on
    its own. Without `-r`, a nested source is a different directory and is
    scanned (top level only), like its ancestor.
- **Planning:** each directory is still planned alone with `plan_directory`
  against its own entries. `source_root` for relative-path tie-breaking is the
  resolved source the directory was scanned from.
- **Execution and reporting:** one exiftool batch read across all sources, one
  rename log per real run, one combined report: per-file `[in-place]` lines,
  errors, skipped files, libraries, sidecar warnings, and a single summary line
  whose counts cover every source. Exit codes keep feature 5's rules (`0` clean,
  `1` on any file, directory, read, or log error, `2` on invalid arguments).

## Out of scope

- `-o/--output`, `--copy`, consolidation, global `_NN` across directories,
  `<dest>` overlap handling, move/copy log rows, and cross-device transfers
  (6b). Passing `-o` stays an argparse error until 6b.
- Duplicate detection (6c); in-place mode never skips duplicates.
- Reporting every invalid source at once; preflight stops at the first one.
- Printing a notice when a source is merged into another.
- Changes to the planner, executor, log format, or summary wording.
- README and packaging (7).

## Build loop

`workflow.stepReview` is `feature`: implement all steps, then review the whole
feature once. `workflow.checkpointCommits` is `disabled`: no per-step commits;
`/complete` creates the single feature commit. Run `uv run pytest` after every
step; it must stay green.

## Build steps

- [x] 1. **Multi-source scanning with deduplication** - In
  `src/exif_renamer/scan.py`, add a frozen `SourceTree(root: Path, tree:
  TreeScan)` and `scan_sources(roots: Sequence[Path], *, recursive: bool) ->
  tuple[SourceTree, ...]`. It takes already-resolved roots, orders them by
  `(len(root.parts), root)`, stats each root, skips one whose `(st_dev,
  st_ino)` is already in the set of listed directories, otherwise calls
  `scan_tree` and adds the identity of every directory in that tree's `scans`
  to the set. A root that cannot be stat'ed is not skipped; `scan_tree` reports
  it as a `ScanError` as today. `scan_tree` itself is unchanged.
  Done when `tests/test_scan.py` covers: two sibling sources both scanned; the
  same root twice scanned once; a nested source under `-r` dropped; the same
  nested source without `-r` scanned (top level of each); a nested source under
  a hidden directory under `-r` still scanned; a root given before its ancestor
  in input order still dropped under `-r`; and `uv run pytest` passes.

- [x] 2. **CLI multiple sources and preflight** - In `src/exif_renamer/cli.py`,
  make the positional argument `directories` (`nargs="+"`, metavar
  `directory`, help "directories to rename in place"). `main` validates every
  source in argument order (directory check, then library refusal) before
  calling `run`, then passes the resolved paths. `run(directories:
  Sequence[Path], ...)` resolves its inputs, calls `scan_sources`, sends every
  tree's media to one `resolve_captures` call, plans each directory with its
  tree's root as `source_root`, and merges the trees' scans, errors, and
  libraries into the single report. Update the `run` helper and the
  `fake_run` test in `tests/test_cli.py` to the new signature, and replace
  `test_main_rejects_second_directory`, which no longer holds.
  Done when `tests/test_cli.py` covers: two sources renamed in place in one
  run with independent `_NN` (same capture second gets `_00` in each), one log
  holding both directories' rows, and one summary; the same directory given
  twice renames each file once with no errors; an invalid second source
  (missing path, a file, or inside a library) exits `2` and leaves the valid
  first source untouched; `main` passes resolved paths for every source; and
  `uv run pytest` passes.

- [x] 3. **CLI verification** - Run the CLI against a temporary sample tree
  per `coding-standards.md` CLI Verification, using real `exiftool` when it is
  installed: two sources with `--dry-run`, the same pair for real, and an
  invalid source. Done when the observed output and exit codes match the
  contract above and are recorded in the review handoff; if `exiftool` is not
  installed, say so and rely on the step 2 tests.
  Evidence (real `exiftool`, scratch tree `day1/`, `day2/`, `day2/sub/`, each
  with `IMG_1.JPG` dated `2024:05:03 14:30:25`, log dir in scratch):
  - `day2 day1 alias(->day1)` with `-r --dry-run`: 3 `[in-place, dry-run]`
    lines, `Summary: 3 would rename, 0 unchanged, 0 skipped (missing
    metadata), 0 ignored, 0 errors`, exit 0.
  - `day2/sub day2 day1` with `-r`, real: 3 `[in-place]` lines, each directory
    gets `2024-05-03_143025_00.jpg`, log with 3 `rename` rows, exit 0.
  - Rerun `exif-renamer day1 day2 -r --dry-run`: `Summary: 0 would rename,
    3 unchanged, ...`, exit 0.
  - `exif-renamer day1 nope` and `exif-renamer day1 <file>`: `exif-renamer:
    error: not a directory: <path>`, exit 2.

- [x] 4. **Repair F-01: alias-safe source deduplication** - Depth ordering
  alone cannot guarantee ancestors first: a macOS firmlink spelling (for
  example `/System/Volumes/Data/Users/...` for `/Users/...`) survives
  `Path.resolve()`, so an ancestor can be spelled deeper than its descendant
  source. In `scan_sources`, after scanning a root, also drop any earlier kept
  source whose root identity appears among the new tree's listed directories;
  that source's walk is a subset of the new one. Keep the depth ordering and
  the skip of already-listed roots. In this rare alias case a directory may be
  listed twice, but it is still planned once.
  Done when `tests/test_scan.py` covers a descendant source given through a
  shorter spelling than its ancestor (via the macOS firmlink of `tmp_path`,
  skipped where no such alias exists) and `scan_sources` keeps only the
  ancestor; `tests/test_cli.py` shows the same input renames each file once
  with exit 0; F-01 is marked `fixed`; and `uv run pytest` passes.

- [x] 5. **Repair F-03 and F-04: failed directories and alias test helper** -
  In `scan_sources`, also count the identity of every `tree.errors` path as
  covered, so a source that cannot be listed (given twice, or nested under a
  recursive ancestor whose walk also failed on it) is attempted and reported
  once. Move the firmlink helper to `tests/conftest.py` as the `firmlink_of`
  fixture, comparing only `(st_dev, st_ino)`, and use it from both test
  modules. Done when `tests/test_scan.py` covers an unreadable root given
  twice and an unreadable child given with its recursive ancestor, each
  yielding exactly one `ScanError` (skipped when running as root); F-03 and
  F-04 are marked `fixed`; and `uv run pytest` passes with the firmlink tests
  run, not skipped, on macOS.

## Files / areas

- `src/exif_renamer/scan.py` - `SourceTree`, `scan_sources`
- `src/exif_renamer/cli.py` - argument parsing, preflight, multi-source `run`,
  `_plan_tree` per source root, merged report
- `tests/test_scan.py`, `tests/test_cli.py`, `tests/conftest.py`

## Data / contracts

- `SourceTree(root, tree)`: `root` is the resolved source path; `tree` is the
  unchanged `TreeScan`.
- Directory identity: `(st_dev, st_ino)` from `os.stat`, used only in memory.
- CLI: `exif-renamer directory [directory ...] [-r] [--dry-run]
  [--assume-video-local] [--fallback-mtime]`.
- No change to `PlannedOperation`, `DirectoryPlan`, the log CSV, or the
  summary line.

## Testing

Unit tests in `tests/test_scan.py` for ordering and deduplication with
`tmp_path` trees, and in `tests/test_cli.py` with the existing `FakeReader`
for multi-source runs and preflight. A case-variant spelling of the same
directory is covered through the `(st_dev, st_ino)` identity (same directory
twice, and via a symlinked path); a case-only spelling test runs only when
`tmp_path` is on a case-insensitive filesystem and is skipped otherwise.
Verification of the real CLI is step 3.

## Notes for the AI

- Never scan or plan one directory twice; a duplicate plan would race two
  renames on the same files. The identity set is the guard, not path strings.
- Keep `scan_tree`, `plan_directory`, and `execute_renames` unchanged; this
  feature only widens the input and merges results.
- pytest's `tmp_path` is already resolved, so existing path assertions should
  hold after switching `run` from `absolute()` to `resolve()`; confirm when the
  suite runs.
- Keep the code ready for 6b to add `-o` without reshaping preflight: put
  validation in one small function in `cli.py`, not spread across `main`.


<!-- blueprint:completion {"schemaVersion":2,"specBytes":10750,"specSha256":"b16e132365f4dbc28e7e8e7d9ee64b91813c93840886cad0a7e11eaed67406c7","branch":"refs/heads/feature/multi-folder-in-place-input-and-preflight-validation","head":"368641939fb047e5880aadd0bac13729407f30b8","baseRef":"refs/heads/main","baseCommit":"ca11a0e11943ff5c5ba190cc72e6d8b001ac5e9e","sourceTree":"22ac7f03b84b43bbb6c6296dd74d442bdf07c6c9","landing":"local-merge","absentOptional":[]} -->

## Findings

### 6a/F-01 [P2] closed - Depth ordering lets a firmlinked alias plan one directory twice

**File:** src/exif_renamer/scan.py:156
**Found:** 2026-12-06 by /audit independent (scope: current; lens: quality, tests)
**Why it matters:** `scan_sources` assumes that after `Path.resolve()` an ancestor always has fewer path parts than its descendants. macOS firmlinks break that: `/System/Volumes/Data/Users/...` and `/Users/...` are the same directories (same `st_dev`/`st_ino`) but `resolve()` keeps both spellings. Given `-r /System/Volumes/Data/<x>/trip <x>/trip/day1`, the shallower `day1` is scanned first, then the deeper ancestor's walk lists `day1` again. Reproduced in the scratch dir: dry-run printed day1's files twice ("5 would rename" for 3 files); the real run renamed each file once but reported 2 spurious "source is missing" errors and exited 1. The executor's never-overwrite guard prevented data loss, but the Goal's contract that no directory is scanned or planned twice is violated.
**Suggested fix:** After scanning a root, drop any earlier-kept source whose root identity appears in the new tree's listed directories (or skip directories already in `listed` when collecting a later tree), and add a test that uses a directory alias where the ancestor spelling is deeper. Nothing needs deleting; no current requirement is lost.
**Resolution:** Fixed in build step 4: `scan_sources` now also drops an earlier kept source whose root identity a later tree lists, so a deeper-spelled ancestor alias replaces the descendant source. Covered by `test_recursive_drops_descendant_when_ancestor_alias_is_spelled_deeper` and `test_descendant_given_shorter_than_its_ancestor_alias_is_renamed_once` (both failed on the previous code). Awaiting re-review.
Closed 2026-12-06 by /audit independent re-review: `scan_sources` (src/exif_renamer/scan.py:155-166) now drops an earlier kept source whose root identity the new tree lists; a dropped source's walk is a subset of the replacing tree because both use the same `scan_tree` rules from a directory the replacing walk entered. Both regression tests ran (not skipped) in `uv run pytest` (209 passed), and a real-exiftool dry run of `cli.run([/System/Volumes/Data/<scratch>/v, v/day2/sub, v/day2], recursive=True)` reported each of 3 files once (`3 unchanged, 0 errors`, exit 0). No new defect introduced by the repair.

### 6a/F-02 [P3] closed - Step 3 CLI verification evidence is not recorded in the handoff

**File:** blueprint/context/current-feature.md:105
**Found:** 2026-12-06 by /audit independent (scope: current; lens: tests)
**Why it matters:** Build step 3 is checked, and its done-when requires the observed CLI output and exit codes to be "recorded in the review handoff", but the pending request in `review.md` contained no such record. The reviewer re-ran the verification with real exiftool (two sources plus a symlink alias with `--dry-run`, the same set for real via `cli.run(..., log_dir=<scratch>)`, and a missing second source) and the output matched the contract, so this is an evidence gap only.
**Suggested fix:** Record the step 3 command output (or point to this receipt's Evidence) in the spec or handoff before `/complete`.
**Resolution:** Step 3 in `blueprint/context/current-feature.md` now records the observed commands, output, and exit codes. Awaiting re-review.
Closed 2026-12-06 by /audit independent re-review: step 3 in the spec records the commands, output, and exit codes, and the reviewer reproduced them with real exiftool on a scratch tree (dry run 3 would rename; real run 3 renamed with one 3-row log; rerun 3 unchanged; missing source and file source both `not a directory`, exit 2).

### 6a/F-03 [P3] closed - An unreadable source is scanned and reported twice

**File:** src/exif_renamer/scan.py:159
**Found:** 2026-12-06 by /audit independent (scope: current; lens: quality)
**Why it matters:** `scan_sources` records only successfully listed directories in `listed`. A source directory that exists but cannot be listed (for example mode 000) is never added, so giving it twice, or giving it as a source nested under a recursive ancestor whose walk also failed on it, scans it twice and prints the same `Permission denied` error twice with `2 errors` in the summary. Reproduced in the scratch dir with `cli.run([locked, locked], recursive=True, dry_run=True)` and `cli.run([trip, trip/locked], recursive=True, dry_run=True)`. Exit code (1) and file safety are unaffected; only the Goal's "no directory is scanned twice" and the error count are off.
**Suggested fix:** Also add the identities of the scanned root and of each `tree.errors` path to the covered set (when they stat), so a failed directory is attempted once. Add a `test_scan.py` case for the same unreadable root twice. Nothing needs deleting; no current requirement is lost.
**Resolution:** Fixed in build step 5: `scan_sources` now counts the identity of every `tree.errors` path as covered, so an unlistable source is attempted and reported once. Covered by `test_unreadable_root_given_twice_is_attempted_once` and `test_unreadable_child_given_with_its_recursive_ancestor_is_attempted_once` (both failed on the previous code). Awaiting re-review.
Closed 2026-12-06 by /audit independent re-review (target 3686419): `scan_sources` (src/exif_renamer/scan.py:162-166) adds the identity of every scanned directory and every `tree.errors` path to the covered set before the next root is considered, so a repeated or nested unlistable source is skipped. Both regression tests ran in `uv run pytest` (211 passed, none skipped), and a real-exiftool scratch run reported one `Permission denied` error for `cli.run([locked, locked], recursive=True, dry_run=True)` and for `cli.run([v, v/locked], recursive=True, dry_run=True)`. No new defect: an errored path can drop an earlier kept source only if that same directory failed to list, which yields the same error either way.

### 6a/F-04 [P3] closed - Firmlink alias helper compares whole stat results and is imported across test modules

**File:** tests/test_scan.py:287
**Found:** 2026-12-06 by /audit independent (scope: current; lens: tests)
**Why it matters:** `firmlink_of` skips unless `os.stat(alias) == os.stat(path)`, which compares atime, mtime, and ctime as well as identity. Any timestamp change between the two calls turns the F-01 regression tests into a silent skip instead of a run. `tests/test_cli.py:8` imports it with `from test_scan import firmlink_of`, which relies on pytest's rootdir `sys.path` insertion and sits between two `exif_renamer` imports. Both tests currently run (209 passed, no skips), so this is robustness only.
**Suggested fix:** Compare `(st_dev, st_ino)` only, and move `firmlink_of` to a `tests/conftest.py` fixture or helper. No current requirement is lost.
**Resolution:** Fixed in build step 5: the helper is now the `firmlink_of` fixture in `tests/conftest.py`, comparing only `(st_dev, st_ino)`; both test modules use the fixture and the cross-module import is gone. Full suite: 211 passed, none skipped. Awaiting re-review.
Closed 2026-12-06 by /audit independent re-review (target 3686419): `tests/conftest.py:7-22` compares only `(st_dev, st_ino)` and is consumed as a fixture at tests/test_scan.py:285 and tests/test_cli.py:463; `tests/test_cli.py` no longer imports from `test_scan`. `uv run pytest -rs` reported 211 passed with no skips, so both firmlink regression tests ran.

## Independent review

**Status:** passed
**Target commit:** 368641939fb047e5880aadd0bac13729407f30b8
**Base commit:** ca11a0e11943ff5c5ba190cc72e6d8b001ac5e9e
**Base ref:** main
**Spec hash:** b16e132365f4dbc28e7e8e7d9ee64b91813c93840886cad0a7e11eaed67406c7
**Prepared by:** claude
**Builder model:** claude-opus-5-5
**Requested reviewer:** claude
**Requested model:** claude-opus-5-5
**Requested execution:** automatic
**Requested at:** 2026-12-06T12:52:52Z
**Workflow:** regular
**Check required:** no
**Reviewer adapter:** claude
**Reviewer model:** claude-opus-5-5
**Reviewer context:** fresh subagent
**Actual execution:** automatic
**Reviewed at:** 2026-12-06T12:54:18Z
**Scope:** current
**Lenses:** quality, security, performance, tests
**Verdict:** passed
**Check result:** not-required

### Commands

- `git rev-parse HEAD` / `git merge-base main HEAD` / `shasum -a 256 blueprint/context/current-feature.md` / `git status --porcelain --untracked-files=all`: pass (HEAD, merge base, and spec hash match the request; only review.md and findings.md differ)
- `uv run pytest -q -rs`: pass (211 passed, 0 skipped)
- `uv run python <scratch>/rv_drive.py <scratch>/rv` (real exiftool, `cli.run(..., log_dir=<scratch>/logs)`): pass
- `uv run exif-renamer <scratch>/v/day1 <invalid> --dry-run` for a missing path, a file, and a path inside a `.photoslibrary`, plus `-o x`: pass (exit 2, expected messages)

### Evidence

- Delta reviewed: src/exif_renamer/scan.py (`SourceTree`, `_identity`, `scan_sources`), src/exif_renamer/cli.py (`directories` nargs, `_plan_sources`, `_merge`, `run`, `_preflight`, `main`), tests/conftest.py, tests/test_scan.py, tests/test_cli.py, blueprint/build-plan.md, blueprint/context/current-feature.md.
- Real exiftool on a scratch tree `v/{day1,day2,day2/sub,locked(000)}`: `-r --dry-run [day2, day1, day2/sub]` 3 would rename, 0 errors, exit 0; firmlinked ancestor `/System/Volumes/Data/.../v` plus shorter `v/day2/sub` listed each file once with one `locked` error, exit 1; `[locked, locked]` and `[v, v/locked]` each reported one `Permission denied`, exit 1; real `-r [day2/sub, day2, day1]` 3 renamed, each directory got `2024-05-03_143025_00.jpg`, one log with 3 `rename` rows, exit 0; rerun 3 unchanged, exit 0.
- Preflight: missing second source and file second source print `not a directory: <path>`, library child prints `refusing to rename inside application library: <...>.photoslibrary`, `-o` stays an argparse error; all exit 2 with the first source untouched.
- Invariant check: a kept source is dropped only when a later tree lists or fails on its root; with walks that never follow symlinks or enter hidden/library directories, the dropped walk is a subset of the replacing one, so no directory is planned twice.
- Security: inputs are local CLI arguments; library refusal resolves paths before checking; no new trust boundary. Performance: one extra `stat` per listed directory and an O(sources^2) list filter, negligible.

### Findings

- F-03 [P3] closed (re-review verified)
- F-04 [P3] closed (re-review verified)
- No new findings

### Remaining risk

- No lint, format, or typecheck command is configured, so those signals are unavailable.
- No multi-source test asserts merged scan errors or libraries from two different sources in one report; `_merge` is a straightforward concatenation and was exercised only by the locked-directory scratch run.
- Preflight `not a directory` messages echo the argument as given rather than its resolved form; this matches the spec's "existing messages" wording but differs from the canonicalization bullet if read strictly.
- Firmlink coverage depends on macOS `/System/Volumes/Data`; on other platforms those tests skip.

## Try it now

Run or do:

```
uv run exif-renamer . /nonexistent
```

Expected:

```
usage: exif-renamer [-h] [-r] [--dry-run] [--assume-video-local]
                    [--fallback-mtime]
                    directory [directory ...]
exif-renamer: error: not a directory: /nonexistent
```

Exit code 2; nothing in the first source `.` is touched.

This proves:

The CLI accepts several source directories and validates every one, in
argument order, before any file changes.
