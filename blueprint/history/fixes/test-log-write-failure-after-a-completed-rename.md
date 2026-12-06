# Fix: Test log write failure after a completed rename

**Type:** Fix
**Status:** verified
**Branch:** fix/test-log-write-failure-after-a-completed-rename
**Fixes:** F-03

## The problem

When `RenameLog.append` fails after `os.rename` has already succeeded,
`_Run.finish` in `src/exif_renamer/executor.py` counts the op as renamed and
also records the error `renamed, but not logged: ...`. The CLI then prints the
rename line and the error, and exits `1`.

This is the only path where the rename log and the disk disagree, which
matters for a later undo feature built on the log. No test in
`tests/test_executor.py` or `tests/test_cli.py` exercises it, so a regression
(for example, dropping the op from `renamed`, losing the error, or retrying
or rolling back the rename) would pass the suite.

## The fix

Test-only change; the current behavior is the intended contract and stays
as is:

- the file stays at its target with its original bytes (no rollback, no
  retry, nothing deleted);
- the op is in `ExecutionResult.renamed`;
- exactly one error for that op contains `renamed, but not logged`;
- later ops in the same run still execute (a log failure is per-op, not a
  run abort);
- the CLI prints the `[in-place]` rename line, prints the error on stderr,
  counts it in the summary's errors, and exits `1`.

Inject the failure by monkeypatching `RenameLog._write` to raise `OSError`
only after the header has been written (the `log` fixture already wrote it),
so `RenameLog.append` converts it to `RenameLogError` through its real code
path. No product code changes; if a test exposes a behavior that differs from
the contract above, stop and revise this spec instead of changing the code.

## Build steps

- [x] 1. **Cover the log-failure path** - Add one executor test in
  `tests/test_executor.py` with two independent renames where only the first
  `append` fails, asserting all executor bullets above, and one CLI test in
  `tests/test_cli.py` that patches `RenameLog._write` after log creation and
  asserts the CLI bullet.
  **Done when:** both tests pass against the unchanged `executor.py` and
  `cli.py`; temporarily removing `self.renamed.append(op)` or the
  `self.fail(...)` call in `finish` makes the executor test fail (checked
  locally, then reverted); `uv run pytest` is green.

## Verify

- `uv run pytest` - full suite green, including the two new tests.
- `git diff --stat` shows changes only under `tests/` (plus Blueprint
  bookkeeping files).


<!-- blueprint:completion {"schemaVersion":2,"specBytes":2475,"specSha256":"f2fb953a0c6bf9880192180ac541d921c698d69fc76e8a2170aa3a312a21366a","branch":"refs/heads/fix/test-log-write-failure-after-a-completed-rename","head":"0993467100831d466f6201c8fc8079545286aa8f","baseRef":"refs/heads/main","baseCommit":"0993467100831d466f6201c8fc8079545286aa8f","sourceTree":"825a8da565fe61b957bd6440732784bf72b9e39c","landing":"local-merge","absentOptional":[]} -->

## Findings

### test-log-write-failure-after-a-completed-rename/F-03 [P3] closed - Log write failure after a completed rename is untested

**File:** src/exif_renamer/executor.py:146
**Found:** 2026-12-06 by /audit independent (scope: current; lens: tests)
**Why it matters:** When `RenameLog.append` fails after `os.rename` has
already succeeded, `finish` counts the op as renamed and also records the
error `renamed, but not logged`, so the CLI prints the rename line, the error,
and exits 1. This is the only path where the rename log and the disk
disagree, which matters for a later undo feature built on the log. No test in
`tests/test_executor.py` or `tests/test_cli.py` exercises it, so a regression
(for example, dropping the op from `renamed` or losing the error) would pass
the suite.
**Suggested fix:** Add one executor test that monkeypatches the log's
`_write` (or `append`) to raise `OSError` after the header, then asserts the
file sits at its target with its original bytes, the op is in
`result.renamed`, and one error contains `not logged`.
**Resolution:** Covered by
`test_log_failure_after_rename_keeps_file_and_reports_error` (executor:
file at target with original bytes, op in `renamed`, one `renamed, but not
logged` error, next op still renamed and logged) and
`test_log_failure_after_rename_exits_one_and_keeps_file` (CLI: rename line,
stderr error, `1 errors`, exit 1). Removing `self.renamed.append(op)` or the
`self.fail(...)` call in `finish` makes the executor test fail; no product
code changed (fix/test-log-write-failure-after-a-completed-rename).
Closed 2026-12-06 by /audit (scope: current; lenses: all) on the
uncommitted tests over 0993467: the failure is injected through the real
`RenameLog.append` path, assertions cover disk state, `renamed`, the single
error with its cause, the next op still logged, and CLI output and exit code;
`src/` is unchanged and `uv run pytest` passes (192).
