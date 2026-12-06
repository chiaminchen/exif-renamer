# Findings

> **Generated file.** The findings ledger: review findings raised by `/audit`
> against the work in progress, each with a durable ID, severity (P0-P3), and
> status. `/implement` marks repaired findings `fixed`, a later `/audit` pass
> moves them to `closed`, and `/complete` refuses to land while any P0 or P1
> finding is `open` or `fixed`, then archives resolved findings with the work
> and resets this file.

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
