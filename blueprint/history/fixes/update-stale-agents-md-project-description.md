# Fix: Update stale AGENTS.md project description

**Type:** Fix
**Status:** verified
**Branch:** fix/update-stale-agents-md-project-description

## The problem

The "What this is" section of `AGENTS.md` (lines 16 to 18) still carries the
onboarding placeholder:

- "A command-line tool that renames photo files based on their EXIF metadata."
  This undersells the shipped tool: it also renames videos, reads QuickTime
  and XMP dates (not only EXIF), and consolidates folders.
- "> TODO: confirm the exact purpose and naming rules in
  `blueprint/project-plan.md`." The plan has long been confirmed and all
  build-plan features are complete.

`AGENTS.md` is the entry point every AI tool reads first (Claude Code imports it
through `CLAUDE.md`), so the stale line misdescribes the project to every agent.

## The fix

Replace those two lines with a short, accurate description drawn from
`blueprint/project-plan.md` and the README: a local macOS CLI that renames
photos and videos to `YYYY-MM-DD_HHMMSS_NN.<ext>` from their embedded capture
time, in place or consolidated into one destination folder, never overwriting
files; point to `README.md` for usage and `blueprint/project-plan.md` for the
rules. Remove the TODO line.

Must not change: any other section of `AGENTS.md` (workflow, skills,
proportional engineering, Commands), `CLAUDE.md`, or any code. Follow the
Writing standard: no em dashes, en dashes, or ellipsis characters.

## Build steps

- [x] **1. Rewrite the "What this is" description.**
  Edit only the description and TODO lines under `## What this is` in
  `AGENTS.md`.
  **Done when** `git diff` shows changes only inside that section, the section
  no longer contains `TODO`, it states photos and videos, the
  `YYYY-MM-DD_HHMMSS_NN.<ext>` format, in-place and consolidation modes, and
  points to `README.md`; no U+2014, U+2013, or U+2026 in the new text; and
  `uv run pytest` still passes.

## Verify

- `git diff AGENTS.md` touches only the "What this is" description.
- `grep -n "TODO" AGENTS.md` returns nothing.
- `uv run pytest` passes (302 baseline); no code changes.


<!-- blueprint:completion {"schemaVersion":2,"specBytes":2103,"specSha256":"30cb412c6255af184273cad943b608ce9eb096a795e231c2dc49e7110e107822","branch":"refs/heads/fix/update-stale-agents-md-project-description","head":"79852daadcd7fdca6d3925af551e347fed21a6e9","baseRef":"refs/heads/main","baseCommit":"79852daadcd7fdca6d3925af551e347fed21a6e9","sourceTree":"2b91c64f8ba4fc791ebfca1f6c509967098482bf","landing":"local-merge","absentOptional":[]} -->
