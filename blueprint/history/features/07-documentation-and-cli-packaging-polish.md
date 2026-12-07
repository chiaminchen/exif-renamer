# Feature: Documentation and CLI packaging polish

**From build-plan:** feature 7
**Build attempt:** 1
**Branch:** feature/documentation-and-cli-packaging-polish
**Status:** verified

## Goal

Replace the placeholder `README.md` with a complete, accurate user guide for
the shipped CLI in English and Traditional Chinese (Taiwan), with a language
switch between them, and finalize `pyproject.toml` metadata so `uv build` produces
a clean package and `uv tool install .` gives a working `exif-renamer` command.
Every documented behavior must match what the code does today.

## In scope

- `pyproject.toml`: replace the template `description` ("Add your description
  here") with a real one-line description; keep name, version `0.1.0`,
  `requires-python`, the `exif-renamer` script entry point, the `uv_build`
  backend, and the pytest dev group unchanged.
- Two READMEs with identical structure and content, linked to each other:
  - `README.md` - English (GitHub's default page and the package
    `readme`).
  - `README.zh-TW.md` - Traditional Chinese with Taiwan usage.
  - Language switch: the first line under the title of each file is
    `English | [繁體中文](README.zh-TW.md)` in `README.md` and
    `[English](README.md) | 繁體中文` in `README.zh-TW.md`.
  - Commands, flags, file names, paths, tag names, and quoted CLI output stay
    verbatim in both (output is English only).
- Both READMEs, standard format, covering:
  - What it does: `YYYY-MM-DD_HHMMSS_NN.<ext>` naming from embedded capture
    time, lowercase extensions, `.jpeg` -> `.jpg`.
  - Requirements: macOS, Python 3.13, `uv`, and `brew install exiftool`
    (the CLI exits with an install hint when `exiftool` is missing).
  - Installation: `uv tool install .` from a clone, and `uv run exif-renamer`
    for development.
  - Usage: in-place (`exif-renamer <dir> [<dir> ...]`) and consolidation
    (`exif-renamer <dir> [<dir> ...] -o <dest>`) with short examples, and
    `--dry-run` recommended first.
  - Options: `-r/--recursive`, `-o/--output DEST`, `--copy` (requires `-o`),
    `--dry-run`, `--assume-video-local`, `--fallback-mtime`, matching
    `exif-renamer --help`.
  - Supported formats: the photo and video extensions from the plan; `.aae` and
    `.xmp` sidecars are reported, never renamed.
  - How names are chosen: photo and video tag priority, timezone rules (offset
    kept, `Z` converted to local, naive QuickTime video tags read as UTC unless
    `--assume-video-local`), missing metadata skipped unless
    `--fallback-mtime`, `_NN` sequencing and same-second ordering, RAW + JPG
    and Live Photo pairing within one directory, already-formatted files left
    unchanged.
  - Consolidation details: one `_NN` space across sources and `<dest>`, move by
    default, `--copy`, `<dest>` created on real runs, `<dest>` inside a
    recursive source or equal to a source, duplicate skipping (size then
    SHA-256, precedence, no slot, paired sibling slot reuse, never deleted).
  - Safety rules: never overwrite, two-phase case-only renames, cross-device
    transfers via temp file with the source removed only after success, halt on
    fatal I/O (full disk, quota, read-only volume), hidden files, `._*`,
    symlinks, and photo library packages (such as `.photoslibrary`) skipped,
    nothing deleted.
  - Output and exit codes: per-file lines, `skipped (...)` lines, sidecar
    warnings, the summary line for in-place and consolidation, exit `0` vs
    non-zero (`2` for invalid arguments).
  - Rename log: `~/Library/Logs/exif-renamer/YYYYMMDD-HHMMSS.csv`, columns
    `operation,source,target`, real runs only, completed operations only, a
    manual recovery record (no undo command).
  - Development: `uv sync`, `uv run pytest`, `uv build`.

## Out of scope

- Any change to CLI behavior, flags, help text, or output wording.
- A license, PyPI publishing, classifiers, or a version bump (not in the
  plans; the repository is private).
- Post-MVP items (GUI, undo, sidecar renaming, `--timezone`, near-duplicate
  review, date folders).
- `AGENTS.md` and other Blueprint workflow files (its stale "What this is"
  line can be fixed separately).

## Build loop

`workflow.stepReview` is `feature`: build all steps, then stop once for review
of the whole feature. `workflow.checkpointCommits` is `disabled`: no checkpoint
commits between steps. `/complete` creates the final feature commit on
`feature/documentation-and-cli-packaging-polish`.

## Build steps

- [x] **1. Package metadata.**
  Update the `description` in `pyproject.toml`; nothing else in the file
  changes.
  **Done when** `uv build -o <temp dir>` succeeds, the wheel's `METADATA`
  carries the new `Summary`, and installing the built project with
  `uv tool install .` into a throwaway tool directory (`UV_TOOL_DIR` and
  `UV_TOOL_BIN_DIR` under a temp path, so the user's own tools are untouched)
  gives an `exif-renamer` executable whose `--help` prints the current usage;
  `uv run pytest` passes.

- [x] **2. English README.**
  Rewrite `README.md` with the sections listed under In scope and the language
  switch line. Take option
  names and help wording from `exif-renamer --help`, and output line formats,
  summary wording, exit codes, the log path, and skip rules from the code
  (`cli.py`, `executor.py`, `scan.py`, `capture.py`, `planner.py`) rather than
  from memory. No em dashes, en dashes, or ellipsis characters.
  **Done when** every option in `--help` appears in the README, no README
  statement contradicts the code paths above, and `grep` finds no U+2014,
  U+2013, or U+2026 in `README.md`.

- [x] **3. Traditional Chinese README.**
  Write `README.zh-TW.md` as a translation of the finished `README.md`: same
  headings in the same order, same examples, Taiwan terms (for example 檔案,
  資料夾, 預設, 執行, 設定, 影片), no Simplified characters, technical terms in
  English where natural with a Chinese gloss on first use.
  **Done when** both files have the same number of headings and code blocks,
  identical code blocks, both language links resolve to existing files, and
  `grep` finds no U+2014, U+2013, or U+2026 in `README.zh-TW.md`.

- [x] **4. Verify the documented examples.**
  Run each README usage example with `--dry-run` (plus one real
  `--copy` consolidation) against sample files under a temp directory, using
  the real `exiftool`, with the rename log directed away from
  `~/Library/Logs/exif-renamer` (call `cli.run` with a temp `log_dir`). Fix
  both READMEs wherever the observed output differs.
  **Done when** the documented example output lines and summary lines match
  the observed output, and `uv run pytest` passes.

## Files / areas

- `pyproject.toml` - `description` only.
- `README.md` - full rewrite (English).
- `README.zh-TW.md` (new) - Traditional Chinese.

## Data / contracts

- No code, data, or output changes. The README documents existing contracts:
  - Summary (in-place): `Summary: <n> renamed, <n> unchanged, <n> skipped (missing metadata), <n> ignored, <n> errors`
  - Summary (consolidation): `Summary: <n> moved|copied, <n> renamed, <n> unchanged, <n> skipped (missing metadata), <n> skipped (duplicate), <n> ignored, <n> errors`
  - Dry-run uses `would <kind>`.
  - Rename log CSV header `operation,source,target`.

## Testing

`uv run pytest` (baseline 302 passed) must keep passing; this feature adds no
logic, so no new tests. Packaging and README accuracy are verified by the
build, isolated tool install, and dry-run example runs in steps 1 and 4.

## Notes for the AI

- Coding standards, Writing: no em dashes (U+2014); use a hyphen for
  `term - description`; avoid en dashes and the ellipsis character.
- Coding standards, CLI Verification: verify by running the CLI against sample
  files in a temporary directory.
- Do not touch `dist/` (ignored build output); build into a temp directory.
- Never run `uv tool install` against the user's real tool directory.
- Recorded assumptions (reversible, not product-blocking):
  - Decided by the user: the README is bilingual, English and Traditional
    Chinese, with a switch link. Two files are used because GitHub renders no
    in-page language toggle; English stays in `README.md` so the package
    metadata and GitHub's default view keep working.
  - Version stays `0.1.0`; no license field is added.


<!-- blueprint:completion {"schemaVersion":2,"specBytes":8341,"specSha256":"897060357fa9f50a9f2fcb5fc25927e021acbb1934ca1354f5368823fcb098ec","branch":"refs/heads/feature/documentation-and-cli-packaging-polish","head":"093bb1e1c7625946d81871f1f55d0038d7e451e6","baseRef":"refs/heads/main","baseCommit":"093bb1e1c7625946d81871f1f55d0038d7e451e6","sourceTree":"28978a69be405fcf216a5c4b9231edf73697bd3f","landing":"local-merge","absentOptional":[]} -->

## Try it now

Run or do:

```sh
uv build -o /tmp/exif-renamer-build
unzip -p /tmp/exif-renamer-build/exif_renamer-0.1.0-py3-none-any.whl exif_renamer-0.1.0.dist-info/METADATA | grep Summary
```

Expected:

```
Summary: Rename photos and videos to YYYY-MM-DD_HHMMSS_NN.<ext> from their embedded capture time.
```

在 GitHub 上開啟 `README.md`，點標題下方的「繁體中文」連結會切換到 `README.zh-TW.md`，再點「English」會切回來。

This proves:

套件 metadata 帶有新的說明，兩份 README 可以互相切換。
