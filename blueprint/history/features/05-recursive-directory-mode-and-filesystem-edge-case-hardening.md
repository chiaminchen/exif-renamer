# Feature: Recursive directory mode and filesystem edge-case hardening

**From build-plan:** feature 5
**Build attempt:** 1
**Branch:** feature/recursive-directory-mode-and-filesystem-edge-case-hardening
**Status:** verified

## Goal

Let `exif-renamer -r <dir>` rename media in `<dir>` and every subdirectory
beneath it, keeping `_NN` sequences scoped to each directory. Harden scanning
for both modes: skip hidden files, AppleDouble `._*` files, and symlinks, and
report per-directory scan failures as errors without aborting the rest of the
run. Never descend into or rename inside application library packages such
as `.photoslibrary`. The exit code is `0` when the run is clean (including dry-run and clean
skips) and non-zero whenever any file or directory error occurred.

## In scope

- `-r` / `--recursive` flag on the existing single-directory CLI.
- Recursive traversal of real subdirectories in deterministic (sorted) order,
  without following symlinked directories.
- Per-directory planning: each directory is planned with `plan_directory`
  against its own entries, so `_NN` slots and pairing never cross directories
  (pairing is already per directory).
- Skipping, in every directory and in both modes:
  - hidden files (name starts with `.`), which includes AppleDouble `._*`
    files; counted as `ignored`;
  - symlinks to files or directories (already ignored at the top level; keep
    that behavior and its count);
  - hidden directories (name starts with `.`, for example `.Trashes`,
    `.Spotlight-V100`, `.git`), which `-r` does not descend into and does not
    count, matching how non-recursive mode silently passes over subdirectories.
- Application library packages: under `-r`, a subdirectory whose name ends
  (case-insensitively) in one of `LIBRARY_SUFFIXES` = `.photoslibrary`,
  `.photolibrary`, `.migratedphotolibrary`, `.aplibrary`, `.imovielibrary`,
  `.fcpbundle` is not descended into. Each one is reported on stdout as
  `skipped (library): <path>`; it is normal behavior, not an error, and does
  not change the exit code.
- Library target refusal (both modes): when the given directory, after
  `Path.resolve()`, is such a library or lies inside one (any path component
  ends in a library suffix), `main` rejects it through `parser.error` (exit
  `2`) before exiftool runs or any file is touched, with a message naming the
  library path.
- Hidden and AppleDouble names stay in each directory's `existing_names`, so
  they still block targets (never-overwrite invariant).
- Hidden sidecars (`.IMG_1.xmp`, `._IMG_1.AAE`) are not sidecar candidates.
- Partial-error handling: a directory that cannot be listed (for example
  `PermissionError`) is reported as `error: <dir>: <message>` on stderr,
  counted in the summary's errors, and skipped; every other directory is still
  scanned, planned, and renamed. This applies to the root too (root listing
  failure: error, nothing else to do, exit `1`).
- One exiftool batch for all media found across the tree, one rename log per
  real run, one summary for the whole run.
- Exit code `1` when any scan error, read error, or rename failure happened;
  `0` otherwise. Missing `exiftool`, a whole-batch `ExiftoolError`, and log
  creation failure still abort with `1` before any rename.

## Out of scope

- Multiple positional directories, `-o/--output`, `--copy`, consolidation,
  duplicate detection, nested-source deduplication, and `<dest>` overlap
  handling (feature 6).
- README and packaging (feature 7).
- Renaming or moving directories; date-based subfolders.
- Crossing-filesystem or mount-point limits, macOS `UF_HIDDEN` flag detection,
  and generic macOS package detection (Launch Services); only the fixed
  `LIBRARY_SUFFIXES` list is handled.
- Protecting reference-based catalogs (for example Lightroom) whose photos
  live in ordinary folders; that is a README safety note for feature 7.
- Changing executor semantics or the rename log format.

## Build loop

`workflow.stepReview` is `feature`: implement all steps, then review the whole
feature once. `workflow.checkpointCommits` is `disabled`: no per-step commits;
`/complete` creates the single feature commit. Run `uv run pytest` after every
step; it must stay green.

## Build steps

- [x] 1. **Hidden and AppleDouble skipping in `scan_directory`** - In
  `src/exif_renamer/scan.py`, treat any non-directory entry whose name starts
  with `.` as ignored (before media/sidecar classification), while still
  recording its name in `existing_names`. Add `directory: Path` to
  `DirectoryScan` so later steps can carry it per directory.
  **Done when:** new `tests/test_scan.py` cases show `.hidden.jpg`,
  `._IMG_1.JPG`, and `._IMG_1.AAE` are counted as ignored, are neither media
  nor sidecars, and appear in `existing_names`; existing scan tests pass;
  `uv run pytest` is green.

- [x] 2. **Tree scanning with per-directory errors** - Add
  `scan_tree(root: Path, *, recursive: bool) -> TreeScan` in `scan.py`.
  `TreeScan` holds `scans: tuple[DirectoryScan, ...]` (sorted by directory
  path), `errors: tuple[ScanError, ...]` (`path: Path`, `message: str`), and
  `libraries: tuple[Path, ...]` (sorted). Non-recursive returns just the root.
  Recursive walks iteratively (explicit stack, no Python recursion limit),
  descending only into entries where `entry.is_dir(follow_symlinks=False)` is
  true, the name does not start with `.`, and the name does not end in a
  `LIBRARY_SUFFIXES` suffix (case-insensitive); such library directories are
  collected in `libraries` instead. Also add
  `library_containing(path: Path) -> Path | None`, which returns the
  outermost resolved ancestor-or-self whose name ends in a library suffix.
  An `OSError` while listing a directory becomes a `ScanError` and that
  directory's subtree is skipped; other directories continue.
  **Done when:** `tests/test_scan.py` covers nested directories in sorted
  order, a symlinked directory not followed (and counted ignored in its
  parent), a hidden directory not descended, `Photos Library.photoslibrary`
  and `Old.APLIBRARY` not descended and listed in `libraries` while their
  media is untouched by the scan, non-recursive mode ignoring subdirectories,
  `library_containing` for a library root, a path inside one, and an
  ordinary path (`None`), and an unreadable subdirectory (`chmod 0o000`,
  skipped when running as root) yielding one `ScanError` while siblings are
  still scanned; `uv run pytest` is green.

- [x] 3. **CLI `-r` flag, per-directory planning, and exit codes** - In
  `src/exif_renamer/cli.py`: add `-r/--recursive`; pass `recursive` through
  `run()`; replace `scan_directory` with `scan_tree`; resolve captures for all
  media in one reader call; group captures by `path.parent` and call
  `plan_directory` once per `DirectoryScan` with that scan's
  `existing_names` and `source_root=root`; on real runs create one
  `RenameLog` and call `execute_renames` once per directory (its documented
  single-directory contract), aggregating results. Report scan errors as
  `error: <dir>: <message>` on stderr, include them in the summary's error
  count, and return `1` when any error occurred. Print
  `skipped (library): <path>` on stdout for each `TreeScan.libraries` entry.
  In `main`, before calling `run`, reject a directory for which
  `library_containing` returns a path via `parser.error` (exit `2`). The
  summary line format stays
  the same, with counts summed across directories; per-operation lines keep
  absolute paths. `label` is unchanged (`[in-place]` /
  `[in-place, dry-run]`).
  **Done when:** `tests/test_cli.py` covers: `-r` renames files in root and a
  nested subdirectory with independent `_00` slots for the same capture
  second; without `-r` the subdirectory is untouched; `-r --dry-run` changes
  nothing and writes no log; a real `-r` run writes one log with rows from both
  directories; hidden/AppleDouble files are untouched and counted ignored;
  an unreadable subdirectory gives exit `1` while other directories are still
  renamed; `-r` over a tree containing `X.photoslibrary/originals/` prints
  `skipped (library)`, leaves every file inside the library untouched, and
  exits `0` when nothing else failed; `main` rejects a `.photoslibrary`
  directory and a path inside one with exit `2`, in both modes, before the
  reader is called; `main(["-r", dir])` parses the flag; existing CLI tests still pass;
  `uv run pytest` is green.

## Files / areas

- `src/exif_renamer/scan.py` - hidden skip, `DirectoryScan.directory`,
  `scan_tree`, `TreeScan`, `ScanError`, `LIBRARY_SUFFIXES`,
  `library_containing`.
- `src/exif_renamer/cli.py` - `-r` flag, tree flow, per-directory plan and
  execute, scan-error and skipped-library reporting, library target refusal,
  exit code.
- `tests/test_scan.py`, `tests/test_cli.py` - new cases.
- No changes expected in `planner.py`, `executor.py`, `capture.py`, or
  `exiftool.py`.

## Data / contracts

- `DirectoryScan(directory, media, sidecars, existing_names, ignored)` -
  in-memory only.
- `ScanError(path: Path, message: str)`; `TreeScan(scans, errors, libraries)`
  - in-memory only.
- `LIBRARY_SUFFIXES` - fixed tuple, matched case-insensitively against the
  directory name: `.photoslibrary`, `.photolibrary`, `.migratedphotolibrary`,
  `.aplibrary`, `.imovielibrary`, `.fcpbundle`.
- Output line for a skipped library: `skipped (library): <absolute path>`
  (stdout). Summary line unchanged.
- CLI: `exif-renamer [-r] [--dry-run] [--assume-video-local]
  [--fallback-mtime] <directory>`.
- Rename log CSV format unchanged; a recursive run writes one file covering all
  directories.
- Exit codes: `0` clean (including dry-run and clean skips); `1` on any scan,
  read, or rename error, missing `exiftool`, batch exiftool failure, or log
  creation failure; `2` from argparse for invalid arguments, including a
  target that is or lies inside an application library.

## Testing

- `uv run pytest` (171 passing at spec time).
- Use `tmp_path` trees and the existing `FakeReader`; no real exiftool.
- Permission-based tests must restore permissions in teardown and skip when
  `os.geteuid() == 0`.

## Notes for the AI

- Executor `source_names` is keyed by bare file name, which is only correct
  within one directory; that is why execution runs once per directory. Do not
  pass a cross-directory list to `execute_renames`.
- Keep hidden names in `existing_names`; dropping them would let a target
  overwrite a hidden file's slot check.
- Sorting directories and entries keeps output and slot assignment
  deterministic.
- `match_sidecars` already indexes by parent directory, so it works across the
  tree unchanged when given all done sources and all sidecars.
- Proportionality: no new dependency, no config surface; standard library
  `os.scandir` only.

## Open questions

These do not block implementation; the spec uses the stated default.

- **Hidden directories**: the plans say "skip hidden" without distinguishing
  files and directories. Default in this spec: also skip hidden directories
  under `-r`.


<!-- blueprint:completion {"schemaVersion":2,"specBytes":11072,"specSha256":"d751486e18b4455b5047a9a44fee2d1fc744932227e7046402c405012a3175df","branch":"refs/heads/feature/recursive-directory-mode-and-filesystem-edge-case-hardening","head":"702477cbf40de9d256f4c7ac2adb77c3dfc06f94","baseRef":"refs/heads/main","baseCommit":"b3eec52504717f33923ad479e18b0235f4609460","sourceTree":"c3f58e2970356459a5ab9a6d8e33e23acf502b33","landing":"local-merge","absentOptional":[]} -->

## Independent review

**Status:** passed
**Target commit:** 702477cbf40de9d256f4c7ac2adb77c3dfc06f94
**Base commit:** b3eec52504717f33923ad479e18b0235f4609460
**Base ref:** main
**Spec hash:** d751486e18b4455b5047a9a44fee2d1fc744932227e7046402c405012a3175df
**Prepared by:** claude
**Builder model:** claude-opus-5-5
**Requested reviewer:** claude
**Requested model:** claude-opus-5-5
**Requested execution:** automatic
**Requested at:** 2026-12-06T12:07:55Z
**Workflow:** regular
**Check required:** no
**Reviewer adapter:** claude
**Reviewer model:** claude-opus-5-5
**Reviewer context:** fresh subagent
**Actual execution:** automatic
**Reviewed at:** 2026-12-06T12:09:19Z
**Scope:** current
**Lenses:** quality, security, performance, tests
**Verdict:** passed
**Check result:** not-required

### Commands

- `git rev-parse HEAD`: pass (equals Target commit)
- `git merge-base main 702477c`: pass (equals Base commit)
- `shasum -a 256 blueprint/context/current-feature.md`: pass (equals Spec hash; spec is tracked)
- `git status --porcelain --untracked-files=all` and `git diff --name-only <target>`: pass (only `blueprint/context/review.md` differs)
- `uv run pytest`: pass (189 passed)
- `uv run exif-renamer -r --dry-run --fallback-mtime <scratch tree>`: pass (unreadable subdir reported on stderr, hidden dir and `._*` skipped, `skipped (library)` printed, exit 1 from the scan and empty-file read errors)
- `uv run exif-renamer --dry-run <scratch>/X.photoslibrary/originals`: pass (refused via argparse, exit 2)

### Evidence

- Reviewed `git diff b3eec52..702477c` for `src/exif_renamer/cli.py`, `src/exif_renamer/scan.py`, `tests/test_cli.py`, `tests/test_scan.py`, plus callers and contracts in `planner.py` (`plan_directory`, `_assign_slots` use of `source_root`), `executor.py` (per-directory `source_names`, temp names), `capture.py` (`resolve_captures` skips the reader for no paths), and `exiftool.py` (chunked argfile over stdin).
- Every step's Done-when in `current-feature.md` maps to a test in the delta; `planner.py`, `executor.py`, `capture.py`, and `exiftool.py` are unchanged as the spec expects.
- Data-integrity invariants hold: symlinks never followed or renamed, hidden names stay in `existing_names`, execution runs once per directory, library targets refused before the reader runs.
- Security lens: local single-user CLI on trusted directories; no new trust boundary, subprocess input, or secret handling in the delta.

### Findings

- F-04 [P3] open - Recursive scan lists every directory twice
- F-05 [P3] open - Root listing failure has no CLI-level test

### Remaining risk

- No lint, format, or typecheck command is configured; those signals are unavailable.
- Check was not required and was not run.
- The real-exiftool CLI run used only empty scratch files in dry-run; real-media recursive renames were verified through `FakeReader` tests only.
- Dashboard activity was not published: this reviewer was restricted from writing `blueprint/.state/run.json`.

## Try it now

Run or do:

```sh
d="$(mktemp -d)/Test.photoslibrary" && mkdir -p "$d" && uv run exif-renamer -r --dry-run "$d"; echo "exit $?"
```

Expected:

```text
usage: exif-renamer [-h] [-r] [--dry-run] [--assume-video-local] [--fallback-mtime] directory
exif-renamer: error: refusing to rename inside application library: /private/var/folders/.../Test.photoslibrary
exit 2
```

This proves: the CLI refuses an application library target before exiftool
runs or any file is touched, and exits with code 2.
