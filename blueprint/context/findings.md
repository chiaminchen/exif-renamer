# Findings

> **Generated file.** The findings ledger: review findings raised by `/audit`
> against the work in progress, each with a durable ID, severity (P0-P3), and
> status. `/implement` marks repaired findings `fixed`, a later `/audit` pass
> moves them to `closed`, and `/complete` refuses to land while any P0 or P1
> finding is `open` or `fixed`, then archives resolved findings with the work
> and resets this file.

### F-03 [P3] open - Log write failure after a completed rename is untested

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
**Resolution:**

### F-04 [P3] open - Recursive scan lists every directory twice

**File:** src/exif_renamer/scan.py:96
**Found:** 2026-12-06 by /audit independent (scope: current; lens: performance, quality)
**Why it matters:** Under `-r`, `scan_tree` calls `scan_directory` (one
`os.scandir`) and then `_subdirectories` (a second `os.scandir`) on the same
directory. On large trees or slow external volumes (SD cards, SSDs are in the
usage model) this doubles directory-listing syscalls. It also splits one
directory's view across two listings: if the second listing fails, the
directory lands in both `scans` (its files are still planned and renamed) and
`errors`, and an entry created between the two listings can be seen by one
pass but not the other. Behavior stays within the spec, so this is a cleanup,
not a defect.
**Suggested fix:** Collect subdirectory and library entries inside the single
`scan_directory` loop (it already branches on `entry.is_dir(follow_symlinks=False)`
at the top), for example by returning them alongside `DirectoryScan` from a
private helper used by `scan_tree`, and delete `_subdirectories`. No current
requirement is lost.
**Resolution:**

### F-05 [P3] open - Root listing failure has no CLI-level test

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
**Resolution:**
