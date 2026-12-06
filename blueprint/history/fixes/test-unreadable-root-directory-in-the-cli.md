# Fix: Test unreadable root directory in the CLI

**Type:** Fix
**Status:** verified
**Branch:** fix/test-unreadable-root-directory-in-the-cli
**Fixes:** F-05

## The problem

Feature 5's contract says that when the root directory cannot be listed, the
CLI reports `error: <dir>: <message>` on stderr, has nothing else to do, and
exits `1`. Only `tests/test_scan.py::test_unreadable_root_is_an_error` covers
the scan layer. No `cli.run()` test covers the CLI path, where `scan_tree`
returns zero `DirectoryScan` entries and one `ScanError`.

`main` already rejects a missing or non-directory path through `is_dir()`, so
the reachable case is an existing root that cannot be listed (permission
denied). A regression in how `run` aggregates an empty tree (for example,
dropping the scan error from the count, or exiting `0`) would pass the suite.

## The fix

Test-only change. The current behavior is the intended contract and stays as
is. With an unreadable root, a real run (not dry-run):

- prints `error: <root>: <message>` on stderr;
- never calls the metadata reader;
- prints `Summary: 0 renamed, 0 unchanged, 0 skipped (missing metadata),
  0 ignored, 1 errors`;
- leaves the files under the root untouched;
- still writes a rename log containing only the CSV header, consistent with
  "every real run leaves a rename log" (this is current behavior; the test
  records it so a later change is deliberate);
- exits `1`.

No product code changes. If the test shows a behavior that differs from the
list above, stop and revise this spec instead of changing the code.

## Build steps

- [x] 1. **Cover the unreadable root in `run()`** - Add one
  `tests/test_cli.py` test, skipped when `os.geteuid() == 0`, that writes a
  media file into the target, `chmod 0o000`s the target, calls `run(...,
  recursive=True)` with `FakeReader`, restores `0o755` in `finally`, and
  asserts every bullet above.
  **Done when:** the test passes against unchanged `cli.py` and `scan.py`;
  temporarily removing `len(outcome.tree.errors)` from the error count in
  `_report` makes it fail (checked locally, then reverted); `uv run pytest`
  is green.

## Verify

- `uv run pytest` - full suite green, including the new test.
- `git diff --stat` shows changes only under `tests/` (plus Blueprint
  bookkeeping files).


<!-- blueprint:completion {"schemaVersion":2,"specBytes":2303,"specSha256":"55a9d2db22f4c7f140690e6a40e4e1eaeae0b47c6986218cf5d3db3c7e4bfa50","branch":"refs/heads/fix/test-unreadable-root-directory-in-the-cli","head":"a6b9d2adcd9a9e602d86bc1b7ac19033d40859d9","baseRef":"refs/heads/main","baseCommit":"a6b9d2adcd9a9e602d86bc1b7ac19033d40859d9","sourceTree":"f81036cb3e14effa35396e80287d4cfa417e712f","landing":"local-merge","absentOptional":[]} -->

## Findings

### test-unreadable-root-directory-in-the-cli/F-05 [P3] closed - Root listing failure has no CLI-level test

**File:** tests/test_cli.py:321
**Found:** 2026-12-06 by /audit independent (scope: current; lens: tests)
**Why it matters:** The spec states that a root listing failure is reported
as `error: <dir>: <message>`, leaves nothing else to do, and exits `1`. Only
`tests/test_scan.py::test_unreadable_root_is_an_error` covers the scan layer;
no `run()` test asserts the stderr line, the summary error count, or exit `1`
when the root itself cannot be listed. `main` guards with `is_dir()`, so the
reachable case is an existing but unreadable root (permission denied), and a
regression in how `run` aggregates a scan with zero `DirectoryScan` entries
would pass the suite.
**Suggested fix:** Add one `tests/test_cli.py` case (skipped as root) that
`chmod 0o000`s the target directory, calls `run(..., recursive=True)` with
`FakeReader`, restores permissions in `finally`, and asserts exit `1`, the
`error: <dir>: ` stderr line, that the reader was not called, and
`1 errors` in the summary.
**Resolution:** Covered by
`tests/test_cli.py::test_unreadable_root_exits_one_and_touches_nothing`:
exit 1, `error: <root>: ` on stderr, reader never called, summary with
`1 errors`, files untouched, and a header-only rename log. Removing the scan
error count from `_report` makes it fail; no product code changed
(fix/test-unreadable-root-directory-in-the-cli).
Closed 2026-12-06 by /audit (scope: current; lenses: all) on the
uncommitted test over a6b9d2a: it drives the real `scan_tree` path through
`cli.run` with a permission-denied root, restores permissions in `finally`,
skips as root, and asserts exit code, stderr line, no reader call, summary
count, untouched files, and the header-only log; `src/` is unchanged and
`uv run pytest` passes (193).
