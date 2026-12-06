# Feature: Safe rename executor and CLI end-to-end flow

**From build-plan:** feature 4
**Build attempt:** 1
**Branch:** feature/safe-rename-executor-and-cli-end-to-end-flow
**Status:** verified

## Goal

Deliver the first usable end-to-end slice: `uv run exif-renamer <dir>` scans
one directory, resolves capture times (feature 2), plans targets (feature 3),
and either previews (`--dry-run`) or performs collision-safe in-place renames.
Real runs write a per-run rename log CSV. Every run prints per-file lines,
sidecar warnings, skipped files, and a summary, and exits with a meaningful
status.

## In scope

- CLI with `argparse`: one positional `<dir>`, plus `--dry-run`,
  `--assume-video-local`, and `--fallback-mtime`.
- Non-recursive scan of the directory's top level. Only regular, non-symlink
  files with a supported media extension are candidates. Symlinks are never
  touched, which is a mandatory invariant in the overview.
- An executor that never overwrites. It renames directly when the target is
  free and uses two phases (temp name, then target) for case-only renames and
  swap/chain collisions.
- A rename log CSV for real runs only.
- Sidecar (`.aae`, `.xmp`) warnings, which are read-only.
- Human-readable output and exit codes.

## Out of scope

- `-r/--recursive` and skipping hidden or `._*` files (feature 5).
- Multiple source directories, `-o/--output`, `--copy`, duplicate detection,
  and cross-device transfers (feature 6). For now, argparse rejects a second
  positional argument as a usage error.
- README and packaging metadata (feature 7).
- Crash recovery of temp names left behind by a crash between phases, undo,
  and renaming sidecars.

## Build loop

`workflow.stepReview` is `feature`. Implement all steps, then stop for one
review of the whole feature. `workflow.checkpointCommits` is `disabled`, so
there are no per-step commits. `/complete` creates the final feature commit.
Run `uv run pytest` after each step, and it must be green before moving on.

## Build steps

- [x] 1. **Directory scan and sidecar matching** (`src/exif_renamer/scan.py`)
  - `scan_directory(directory: Path) -> DirectoryScan`. It holds `media`
    (sorted Paths of regular, non-symlink files whose suffix is a supported
    media extension), `sidecars` (regular, non-symlink `.aae`/`.xmp` files,
    case-insensitive), `existing_names` (every entry name in the directory,
    for the planner), and `ignored` (the count of non-directory entries that
    are neither media nor sidecars, including symlinks of any kind).
    Subdirectories are not counted.
  - `match_sidecars(renamed_sources, sidecars) -> list[SidecarWarning]`. A
    sidecar matches a renamed media file in the same directory when its stem
    casefolds to the media stem (`IMG_1.AAE` matches `IMG_1.HEIC`), or when its
    name casefolds to `<media name>.xmp` (`IMG_1.HEIC.xmp`). Each
    (sidecar, media) pair is reported once, in deterministic order.
  - Done when: `tests/test_scan.py` covers the media, sidecar, and ignored
    split, a symlink to a `.jpg` counted as ignored rather than as media, a
    subdirectory left out, both sidecar match rules, case-insensitivity, and
    no match for an unrelated stem. `uv run pytest` is green.

- [x] 2. **Rename log writer** (`src/exif_renamer/executor.py`, first half)
  - `RenameLog.create(log_dir: Path, now: datetime) -> RenameLog` creates
    `log_dir` on demand. It opens `YYYYMMDD-HHMMSS.csv` with exclusive create
    (mode `x`), so it never overwrites an existing log, and writes the header
    `operation,source,target`. Any `OSError` raises `RenameLogError` before
    any rename happens.
  - `append(operation, source, target)` writes one row with absolute paths
    through `csv.writer` and flushes, so completed rows survive a later crash.
    `close()` closes the file. Rows use `newline=""` and UTF-8.
  - The default log dir is `Path.home() / "Library/Logs/exif-renamer"`. It is
    a parameter of the run function, not a CLI flag.
  - Done when: tests show the header and rows round-trip through `csv.reader`
    (including a path with a comma), `RenameLogError` when the log dir cannot
    be created (for example, a file sits at that path), and an existing log
    file with the same name is left untouched with `RenameLogError` raised.
    `uv run pytest` is green.

- [x] 3. **Collision-safe executor** (`src/exif_renamer/executor.py`,
  second half)
  - `execute_renames(operations, log) -> ExecutionResult` takes the planner's
    `rename` operations (`unchanged` ones are ignored) for one directory. It
    returns `renamed: list[PlannedOperation]` and
    `errors: list[RenameError(source, target, message)]`.
  - Algorithm, in order:
    1. **Preflight per op:** the source must still exist as a regular,
       non-symlink file. If not, record an error and drop the op.
    2. **Classify** with `os.path.lexists(target)`, which reports a
       case-variant as existing on case-insensitive APFS:
       - free: nothing is at the target.
       - needs-temp: the target name casefolds to the name of a pending
         op's source. This covers case-only renames, swaps, and chains.
       - blocked: something not in the plan is at the target. Record the
         error `target exists`, never rename, and leave the source as is.
    3. **Phase 1:** rename each needs-temp source to a fresh temp name in the
       same directory, `.exif-renamer-tmp-<token>-<n><original suffix>`. The
       token comes from `secrets.token_hex(4)` once per run, and the temp
       must not `lexists`. On failure, record an error and leave the source
       untouched.
    4. **Phase 2a:** rename free ops. Re-check `lexists(target)` right before
       each `os.rename`. Append a log row after each success.
    5. **Phase 2b:** rename temp to target. Re-check `lexists(target)` first.
       On success, log the row with the *original* source path. On failure,
       try to rename the temp back to its original name when that name is
       free. If that restore also fails, the error message names the temp
       path where the file now sits.
  - The executor never calls `os.replace` and never deletes or unlinks
    anything.
  - Done when: `tests/test_executor.py` on `tmp_path` covers a simple rename,
    a two-file swap (A->B, B->A), a chain (A->B, B->C), a case-only rename
    (`IMG.JPG` -> `img.jpg`; the assertions use exact name listing via
    `os.listdir`, so they hold on both case-sensitive and case-insensitive
    filesystems), a foreign file at the target (both files keep their bytes,
    error recorded), a source that vanished before execution, a failure
    injected into phase 2b with the temp restored (monkeypatched
    `os.rename`), and log rows matching only completed ops. All checks
    compare file contents, so none prove an overwrite by name alone.
    `uv run pytest` is green.

- [x] 4. **CLI wiring, output, and exit codes** (`src/exif_renamer/cli.py`,
  `src/exif_renamer/__init__.py`)
  - `__init__.main()` delegates to `cli.main()`, so the `pyproject.toml`
    script entry stays unchanged. `cli.main(argv=None) -> int` is thin and
    calls `run(directory, *, dry_run, assume_video_local, fallback_mtime,
    reader=..., log_dir=..., now=..., out=..., err=...) -> int`. The default
    reader is feature 2's exiftool reader. Tests inject a fake reader.
  - Argument validation: if `<dir>` is not an existing directory, call
    `parser.error`, which exits with 2.
  - Flow:
    1. scan
    2. `resolve_captures` on media
    3. `plan_directory` with `existing_names`
    4. sidecar warnings for planned `rename` sources
    5. dry run: print only; real run: create the log first (on failure,
       print to stderr and exit 1 with no rename attempted), then execute
    6. print the summary
  - Output to stdout:
    - one line per rename, `[in-place] <source> -> <target>`, or
      `[in-place, dry-run] ...`, with absolute paths in plan order
    - skipped files as `skipped (missing metadata): <path>`
    - read errors as `error: <path>: <detail>` and rename failures as
      `error: <source> -> <target>: <message>`, sent to stderr
    - `sidecar not renamed: <sidecar> (media: <source>)`
    - summary counts: renamed (or "would rename" in dry run), unchanged,
      skipped (missing metadata), ignored, errors
    - `rename log: <path>` on real runs
  - Exit codes:
    - `0`: success, including dry run, zero files, and missing-metadata skips
    - `1`: any exiftool read error, rename failure, log creation failure,
      missing `exiftool` (stderr message includes `INSTALL_HINT`), or
      `ExiftoolError`
    - `2`: argparse usage or path errors
  - Replace the greeting test in `tests/test_cli.py`.
  - Done when: `tests/test_cli.py` drives `run` or `main` on `tmp_path` with a
    fake reader. It covers a dry run that changes nothing and writes no log,
    a real run that renames files and logs rows, `--fallback-mtime` and
    `--assume-video-local` reaching `resolve_captures`, a missing-metadata
    file left untouched with exit 0, an exiftool read error giving exit 1, a
    missing exiftool giving exit 1 with the install hint, a bad path giving
    exit 2, an unwritable log dir giving exit 1 with no rename, and a
    sidecar warning printed with the `.aae` left untouched. Also run a manual
    smoke test (`uv run exif-renamer --dry-run <tmpdir>`) against copies of
    real sample files in a temp directory when `exiftool` is installed, and
    record the output. `uv run pytest` is green.

- [x] 5. **Repair F-01: never strand a staged file behind a blocked chain**
  (`src/exif_renamer/executor.py`)
  - After phase 2a and before any phase 2b rename, iterate to a fixpoint: if
    a staged op's target still exists, it will never free up, because every
    staged source is at its temp name. Restore that op's temp to its original
    name and record the error. A restore can fill another staged op's target,
    so repeat until nothing changes. Only then finish the remaining staged
    ops.
  - Done when: an executor test covers the chain `c->a`, `a->b`, `b->d` with
    `b`'s rename failing (monkeypatched `os.rename`). Every file keeps a
    non-temp name with its original bytes, no error mentions `file left at`,
    and `uv run pytest` is green.

- [x] 6. **Repair F-02: index sidecars instead of comparing every pair**
  (`src/exif_renamer/scan.py`)
  - `match_sidecars` indexes sidecars once by `(parent, casefolded stem)` and
    `(parent, casefolded name)`, then looks up each media file's stem and
    `<name>.xmp`. This is O(N+M) with the same matches and the same order.
  - Done when: the existing sidecar tests still pass unchanged, a scale test
    of 5,000 media plus 5,000 sidecars returns 5,000 warnings, and
    `uv run pytest` is green.

## Files / areas

- New: `src/exif_renamer/scan.py`, `src/exif_renamer/executor.py`,
  `src/exif_renamer/cli.py`, `tests/test_scan.py`, `tests/test_executor.py`.
- Changed: `src/exif_renamer/__init__.py` (delegate to `cli.main`) and
  `tests/test_cli.py` (replace the greeting test).
- Reused unchanged: `capture.resolve_captures`, `exiftool.ensure_exiftool`,
  `ExiftoolNotFoundError`, `ExiftoolError`, `INSTALL_HINT`,
  `media.media_kind`, and `planner.plan_directory`, `PlannedOperation`, and
  `SkippedFile`.
- `pyproject.toml` stays unchanged, because the `exif-renamer =
  "exif_renamer:main"` entry point keeps working.

## Data / contracts

- **Rename log CSV (persisted, user-facing):**
  - path: `~/Library/Logs/exif-renamer/YYYYMMDD-HHMMSS.csv`, using local
    time at run start
  - format: UTF-8, header `operation,source,target`, then one row per
    completed rename; the operation is always `rename` in this feature
  - paths: absolute
  - a real run always creates the log, even with zero renames (header only),
    and never overwrites one
  - not created on dry runs
- **Temp name:** `.exif-renamer-tmp-<8 hex>-<n><original suffix>` in the
  source directory. It exists only between phases.
- **Exit codes:** `0` success, `1` runtime failure, `2` usage.
- **Planning and execution stay CLI-independent.** `scan.py` and
  `executor.py` neither print nor parse arguments, so a later GUI can reuse
  them (overview requirement).

## Testing

`uv run pytest`. These are pure or `tmp_path` filesystem tests only. Steps 1
through 4 each add tests as listed. The executor tests are the
data-integrity gate. No test touches the real `~/Library/Logs`, because the
log dir is always injected. No test requires `exiftool`, because readers are
faked. The manual smoke test in step 4 is evidence only, and is recorded only
if actually run.

## Notes for the AI

- Never use `os.replace`, `shutil.move`, or anything that can replace a
  destination. `os.rename` overwrites silently on POSIX, so every final rename
  is preceded by a `lexists` check. The remaining race is accepted for a
  single-user local tool.
- Prefer comparing casefolded names for needs-temp detection. It is
  conservative on case-sensitive volumes, where it only costs an extra
  rename.
- Keep functions under 50 lines. The executor phases are natural helpers.
- Print user-facing errors to stderr. Catch specific exceptions only at the
  CLI boundary.
- The overview's open question about `--assume-video-local` is already
  resolved: commit `14d1e55` made the UTC default, and `capture.py` exposes
  `assume_video_local`. Wire it directly.

## Open questions

None blocking. These choices are recorded as defaults and can be changed in
review:

- An exiftool read error on one file makes the run exit with 1 (it is
  reported as an error, not a clean skip). Feature 5 may refine exit codes
  for partial errors.
- A second run in the same second finds the log name taken and aborts with
  exit 1, rather than inventing a suffix that the log contract doesn't
  define.
- A crash between phases can leave a `.exif-renamer-tmp-*` file that the log
  does not show. This is the overview's existing open question. This feature
  only makes temp names easy to identify and reports stranded temps on
  handled failures.


<!-- blueprint:completion {"schemaVersion":2,"specBytes":14081,"specSha256":"de208ecc33996fb273fc44b841134cca996d64791fa189ae9c734a26f0019b16","branch":"refs/heads/feature/safe-rename-executor-and-cli-end-to-end-flow","head":"7074af97702a108d67fdbcb4905e6b2f1f3af14c","baseRef":"refs/heads/main","baseCommit":"e3a8dcf6f3e6caa6e29af6ff107a4e2c965caa4e","sourceTree":"bed304ceaa26b96297d5b892d05386695d66ecfd","landing":"local-merge","absentOptional":[]} -->

## Findings

### 4/F-01 [P1] closed - Staged chain can strand a file under a hidden temp name

**File:** src/exif_renamer/executor.py:170
**Found:** 2026-12-06 by /audit independent (scope: current; lens: quality, security, performance, tests)
**Why it matters:** Phase 2b finishes staged ops in plan order without knowing
whether each op's own target will ever be vacated. In a chain `C->A`, `A->B`,
`B->D` where `B` cannot move (a Finder-locked `uchg` file, a permission error,
or a file that appears at `D` after the scan), `C`'s temp is moved into `A`'s
original name first. Then `A->B` fails with `target exists`, and
`fail_from` (executor.py:130-141) cannot restore `A` because the executor itself
just filled that name. The user's photo is left at
`.exif-renamer-tmp-<token>-<n>.jpg`: hidden in Finder, absent from the rename
log, and its old name now holds a different photo. The stranding is avoidable.
Restoring `A` first would leave every file at a visible name. Reproduced end to end
through `cli.run` with a fake reader and planner-produced operations
(`IMG.jpg`->`..._000000_00`, `..._000000_00`->`..._000001_00`, locked
`..._000001_00`->`..._000002_00`). The result was exit 1, and
`.exif-renamer-tmp-cdeee3c3-2.jpg` held the original `..._000000_00.jpg` bytes.
Feature 5 plans to skip hidden files, so a later run would no longer pick the
temp back up. No test covers a staged op whose target's owner fails to move.
**Suggested fix:** Before Phase 2b, resolve blocked staged ops to a fixpoint.
A staged op is blocked when its target is occupied by something that is not a
staged source. Restore each blocked op to its original name, which can mark the
op that targets that name as blocked too. Repeat until nothing changes, then
finish the remaining staged ops. Add an executor test for the chain above,
using a monkeypatched `os.rename` failure on the `B` move, and assert that every
file keeps a non-temp name with its original bytes.
**Resolution:** Fixed in spec step 5. `_Run.release_blocked` restores every
staged file whose target is still occupied after phase 2a, iterating to a
fixpoint, before any phase 2b rename. New test
`test_blocked_middle_of_chain_never_strands_a_staged_file` fails without the
fix and passes with it. The reviewer's `cli.run` probe with a `chflags uchg`
locked file now exits 1 with all three files at their original names and
bytes, and no temp file remains.
Closed 2026-12-06 by independent re-review (fresh subagent, claude-opus-5-5)
of e3a8dcf..7074af9. `_Run.release_blocked` (executor.py:114-133) runs after
phase 2a and before any phase 2b rename, and restores every staged op whose
target is still occupied, repeating to a fixpoint. Restores cannot collide:
a free op's target never matches a staged source (it was absent at
classification), and no phase 2b rename has run yet. Probe with a real
`chflags uchg` lock on `b.jpg` in the chain `c->a`, `a->b`, `b->d` left
`a.jpg`, `b.jpg`, `c.jpg` with their original bytes, no temp file, and no
`file left at` message. Blocked shift chains of 6, 1,000, and 3,000 ops (in
forward and reverse plan order) also left every file at its original name.
No new defect found in the repair.

### 4/F-02 [P2] closed - Sidecar matching is quadratic in media x sidecars

**File:** src/exif_renamer/scan.py:61
**Found:** 2026-12-06 by /audit independent (scope: current; lens: quality, security, performance, tests)
**Why it matters:** `match_sidecars` compares every renamed media path against
every sidecar through `Path` operations. Measured locally: 2,000 HEIC plus
2,000 AAE takes 11.4 s, and 5,000 plus 5,000 takes 72.2 s. This runs after the
renames, on every real run and dry run. An iPhone export folder with one AAE per
edited photo reaches these sizes.
**Suggested fix:** Index sidecars once by `(parent, casefolded stem)` and by
`(parent, casefolded name)`. Then look up each media file's stem and
`<name>.xmp` in that index, which is O(N+M). Behavior and output order stay the
same, and no current requirement is lost.
**Resolution:** Fixed in spec step 6. `match_sidecars` indexes sidecars by
`(parent, casefolded stem)` and `(parent, casefolded name)`, keeping the same
match rules and order. New test
`test_sidecar_matching_scales_to_large_folders` runs 5,000 x 5,000 in 0.14 s.
Closed 2026-12-06 by independent re-review (fresh subagent, claude-opus-5-5)
of e3a8dcf..7074af9. `match_sidecars` (scan.py:51-70) builds one index and
re-checks each hit with `_matches`, so a key hit through the wrong rule
cannot produce a false match. A randomized probe of 3,000 cases (mixed case,
two directories, `<name>.xmp` and stem sidecars) gave output identical to the
brute-force pairwise comparison. The scale test passes in the suite.

## Independent review

**Status:** passed
**Target commit:** 7074af97702a108d67fdbcb4905e6b2f1f3af14c
**Base commit:** e3a8dcf6f3e6caa6e29af6ff107a4e2c965caa4e
**Base ref:** main
**Spec hash:** de208ecc33996fb273fc44b841134cca996d64791fa189ae9c734a26f0019b16
**Prepared by:** claude
**Builder model:** claude-opus-5-5
**Requested reviewer:** claude
**Requested model:** runtime default (exact model not known until reviewer starts)
**Requested execution:** automatic
**Requested at:** 2026-12-06T11:49:03Z
**Workflow:** regular
**Check required:** no
**Reviewer adapter:** claude
**Reviewer model:** claude-opus-5-5
**Reviewer context:** fresh subagent
**Actual execution:** automatic
**Reviewed at:** 2026-12-06T11:52:04Z
**Scope:** current
**Lenses:** quality, security, performance, tests
**Verdict:** passed
**Check result:** not-required


### Commands

- `git rev-parse HEAD`: pass (equals Target commit)
- `git merge-base main HEAD`: pass (equals Base commit)
- `shasum -a 256 blueprint/context/current-feature.md`: pass (equals Spec hash)
- `git status --porcelain --untracked-files=all`: pass (only review.md and findings.md differ)
- `uv run pytest`: pass (171 passed)
- `uv run python <scratch>/probe_exec.py`: pass (executor probes: real `chflags uchg` chain, blocked shift chains, swap with injected phase 2b failure, timing)
- `uv run python <scratch>/probe_sidecar.py`: pass (indexed sidecar matching equals brute force on 3,000 random cases)
- `uv run exif-renamer --dry-run <scratch dir>` and a real `--fallback-mtime` run with `HOME` in scratch: pass (exit 0, log written under scratch HOME, symlink and `.AAE` untouched); missing directory: exit 2
- lint: unavailable (not configured)
- typecheck: unavailable (not configured)

### Evidence

- Reviewed the full e3a8dcf..7074af9 delta: `src/exif_renamer/{scan,executor,cli,__init__}.py`, `tests/test_{scan,executor,cli}.py`, plus `planner.py` to confirm target uniqueness and the casefolded occupied-name set.
- Executor never calls `os.replace`, `shutil.move`, or unlink; every final `os.rename` follows an `os.path.lexists` check (executor.py:137); preflight uses `lstat` and `S_ISREG`, so symlinks are never renamed.
- F-01 repair holds: `release_blocked` restores staged files to a fixpoint before phase 2b. Real locked-file chain probe ended with all files at original names and bytes, no temp file.
- F-02 repair holds: indexed `match_sidecars` matches brute-force output exactly; hits are re-verified by `_matches`.
- Real run with `HOME` in scratch wrote a header plus one row per completed rename; dry run wrote no log.
- Security: no shell, no network, paths passed as absolute `Path` objects; no secrets in scope.

### Findings

- F-01 [P1] closed
- F-02 [P2] closed
- F-03 [P3] open (log-write failure after a completed rename is untested)

### Remaining risk

- Lint and typecheck are unavailable: no command is configured for either.
- A transient `OSError` in phase 2b of a swap or chain, after an earlier staged op has already filled this op's original name, leaves the file at a hidden `.exif-renamer-tmp-*` name. The error message names the path, as the spec allows. Probe reproduced this with an injected failure.
- An interrupt or crash between phase 1 and phase 2 can strand temp names (spec out of scope).
- `release_blocked` is quadratic for a long blocked chain (measured 1.4 s at 1,000 ops and 12.3 s at 3,000). The planner rarely forms long chains, so this is unverified as a reachable problem.
- The remaining `lexists`-then-`rename` race is accepted by the spec for a single-user local tool.
- Check was not required and was not run.

## Try it now

Run or do:

```sh
D=$(mktemp -d); cp "/System/Library/Desktop Pictures/iMac Blue.heic" "$D/IMG_0001.HEIC"
exiftool -q -overwrite_original "-EXIF:DateTimeOriginal=2024:05:03 14:30:25" "$D/IMG_0001.HEIC"; touch "$D/IMG_0001.AAE"
uv run exif-renamer --dry-run "$D"; echo "exit=$?"; ls "$D"
```

Expected:

```text
[in-place, dry-run] <D>/IMG_0001.HEIC -> <D>/2024-05-03_143025_00.heic
sidecar not renamed: <D>/IMG_0001.AAE (media: <D>/IMG_0001.HEIC)
Summary: 1 would rename, 0 unchanged, 0 skipped (missing metadata), 0 ignored, 0 errors
exit=0
IMG_0001.AAE
IMG_0001.HEIC
```

This proves: the CLI derives the target name from the EXIF capture time and
warns that the sidecar is not renamed, while the dry run leaves every file
untouched.
