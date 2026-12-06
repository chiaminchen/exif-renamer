# Fix: List each directory once in recursive scan

**Type:** Fix
**Status:** verified
**Branch:** fix/list-each-directory-once-in-recursive-scan
**Fixes:** F-04

## The problem

Under `-r`, `scan_tree` in `src/exif_renamer/scan.py` lists every directory
twice: `scan_directory` runs one `os.scandir`, then `_subdirectories` runs a
second one on the same directory to find subdirectories and library packages.

- On large trees or slow external volumes (SD cards, SSDs are in the usage
  model) this doubles directory-listing syscalls.
- The two listings can disagree. If the second one fails, the directory lands
  in both `TreeScan.scans` (its files are still planned and renamed) and
  `TreeScan.errors`. An entry created between the listings is seen by only one
  pass.

## The fix

Classify subdirectories in the same `os.scandir` loop that classifies files.

- Add a private helper, for example `_scan_entries(directory)`, that performs
  the one listing and returns the `DirectoryScan` plus the subdirectories to
  descend into and the library packages found (same rules as today: not
  hidden, `entry.is_dir(follow_symlinks=False)`, library by
  `LIBRARY_SUFFIXES`).
- `scan_directory` keeps its public signature and behavior by returning just
  the `DirectoryScan` from that helper.
- `scan_tree` calls the helper once per directory and appends the scan only
  after the listing finished, so a directory whose listing fails appears only
  in `errors`, never in both.
- Delete `_subdirectories`.

Must not break: per-directory `_NN` scoping, hidden/AppleDouble/symlink
ignoring and counts, hidden names kept in `existing_names`, library skipping
and reporting, sorted output, the non-recursive mode (subdirectories still not
descended or reported), and every existing test. No CLI, planner, or executor
change.

## Build steps

- [x] 1. **Single listing per directory** - Implement the helper, rewire
  `scan_directory` and `scan_tree`, delete `_subdirectories`, and add a
  `tests/test_scan.py` case that wraps `os.scandir` (monkeypatch on
  `exif_renamer.scan.os.scandir`) and counts calls per path.
  **Done when:** a recursive scan of the existing `make_tree` fixture calls
  `os.scandir` exactly once per scanned directory and never on skipped
  hidden, symlinked, or library directories; all existing scan and CLI tests
  pass unchanged; `uv run pytest` is green.

## Verify

- `uv run pytest` - full suite green, including the new call-count test.
- Optional manual check: `uv run exif-renamer -r --dry-run <dir with
  subfolders>` prints the same output as before the fix.


<!-- blueprint:completion {"schemaVersion":2,"specBytes":2588,"specSha256":"c410f4b39a7bdbc8704210cf5cadd26e941ac17da3beaec4c6efb11daa858007","branch":"refs/heads/fix/list-each-directory-once-in-recursive-scan","head":"0ad1c7d0120ea6ff3e0c32ae7ea0aa10bc1df527","baseRef":"refs/heads/main","baseCommit":"0ad1c7d0120ea6ff3e0c32ae7ea0aa10bc1df527","sourceTree":"3401d6e42d3392301db3e5f360de47166d1f5f32","landing":"local-merge","absentOptional":[]} -->

## Findings

### list-each-directory-once-in-recursive-scan/F-04 [P3] closed - Recursive scan lists every directory twice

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
**Resolution:** `_scan_entries` lists each directory once and returns its
scan with the subdirectories and libraries found; `scan_tree` appends a scan
only after its listing succeeds and `_subdirectories` is gone
(fix/list-each-directory-once-in-recursive-scan). Covered by
`test_recursive_scan_lists_each_directory_once`.
Closed 2026-12-06 by /audit (scope: current; lenses: all) on the
uncommitted fix over 0ad1c7d: `_scan_entries` is the only `os.scandir`
call, the new test asserts one call per scanned directory and none on hidden,
symlinked, or library directories, an unreadable directory now lands only in
`errors` (scan appended after the listing succeeds), file classification and
ignored counts are unchanged, and `uv run pytest` passes (190).
