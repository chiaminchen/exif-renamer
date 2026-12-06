# Coding Standards

> Conventions for exif-renamer: a Python 3.13 command-line tool managed with
> uv. Adjust as real patterns emerge.

## Stack

- Python 3.13 (`.python-version`), `requires-python = ">=3.13"`
- uv for environments, dependencies, running, and building. Never use pip or the
  system Python; add dependencies with `uv add <pkg>` (dev tools with
  `uv add --dev <pkg>`)
- Build backend: `uv_build`
- Entry point: `exif-renamer = "exif_renamer:main"` in `pyproject.toml`
- No rendering or UI layer; this is a CLI

## Project Structure

- Package code lives in `src/exif_renamer/`
- `main()` stays a thin entry point: parse arguments, call the core logic, map
  errors to exit codes
- Keep pure logic (EXIF field extraction, filename formatting, collision
  handling) separate from filesystem side effects so it can be tested directly

> TODO: choose the argument parser (stdlib `argparse` by default) and the EXIF
> library once the project plan settles them.

## Python Style

- Type hints on all public functions; prefer built-in generics (`list[str]`)
  and `X | None`
- Use `pathlib.Path` for filesystem paths
- Prefer the standard library before adding a dependency
- Functions and variables: snake_case; classes: PascalCase; constants:
  SCREAMING_SNAKE_CASE; modules: short snake_case

> TODO: no linter, formatter, or type checker is configured yet. Ruff and a
> type checker can be added later as an explicit setup step.

## Filesystem Safety

Renaming user files is a destructive operation, so data loss prevention is a
real requirement.

- Never overwrite an existing file silently; detect name collisions first
- Prefer a dry-run or preview path before files are renamed
- Leave files untouched when their EXIF data is missing or unreadable, and
  report them

## Error Handling

- Raise specific exceptions in core logic; catch them at the CLI boundary
- Print user-facing errors to stderr and exit with a non-zero status
- Do not swallow exceptions silently

## Testing

The blueprint installs no test runner; testing is opt-in at the project level,
because the overlay can't know your stack. Adding unit testing is an explicit
setup task the AI can do through the normal workflow, either as a build-plan item
or with `/tests`. The setup should choose the stack-native runner, wire the
scripts or commands, add a small example test, and update the Commands section
of `AGENTS.md`.

When `AGENTS.md` declares a `Verify` command, treat it as the umbrella automated
gate. It combines only the checks this project actually has, in this order when
available: typecheck, tests, then build. The command does not enable an absent
test runner or replace focused evidence. It gives local work and optional CI one
exact command to run. `/ci` owns Verify and CI setup. `/tests` adds the real test
command to Verify when it already exists, but never creates CI only because
testing was configured.

**The opt-in switch is one signal: a `test` command in the Commands section of
`AGENTS.md`.** Declare one and **tests become a gate for logic-bearing steps**,
not an optional extra; leave it out and the loop verifies logic with the evidence
it already uses (run it, a screenshot, the build). Adding the runner is itself a
deliberate step, never a silent mid-step install. This is the single definition
of the switch; the skills and `ai-interaction.md` only point back here.

- **What to test (the scope rule):** pure logic where a wrong answer is possible -
  parsers, formatters, validators, id/slug builders, server actions. These have
  assertable inputs and outputs and real edge cases (empty, missing, malformed).
- **What not to test:** UI components and integration-level surfaces (render or
  export routes, anything driving a real browser or external service). Verify those
  with a screenshot and the build, not brittle unit tests.
- **The gate (when a runner is configured):** a build step that adds in-scope logic
  must ship a passing test in the same reviewable diff. The project's test command
  must be green before the step is approved, before any checkpoint commit, and
  before `/complete` merges. UI and integration-only steps are exempt and ride on
  screenshot plus build evidence.
- **When it's named:** the `/feature` spec's Testing section predicts the coverage,
  `/implement` writes the test with the step, and if a step surfaces logic the spec
  didn't foresee, add a focused test then.
- An empty suite should fail, not pass, so "no tests ran" never looks like "passed".
- Run them via the project's test command (see Commands in `AGENTS.md`), not a
  hardcoded tool name.

Stack binding: this Python project would use pytest, added as a dev dependency
with uv and run through `uv run pytest`. Test files live under `tests/`
(`tests/test_<module>.py`) rather than next to source files. Use temporary
directories (`tmp_path`) for filesystem behavior instead of real user photos.

## CLI Verification

This project has no browser UI, so browser testing does not apply. Verify
behavior by running the CLI (`uv run exif-renamer ...`) against sample files in
a temporary directory and capturing its output.

## Code Quality

- No commented-out code unless specified
- No unused imports or variables
- Keep functions under 50 lines when possible

## Comments

Write code that explains itself; comment only what the code cannot say.
Over-commenting is a common AI tell, so resist it.

- Comment the **why**, not the **what**. Delete any comment that restates the code.
- No banner/header blocks, section dividers, or step-by-step narration of obvious
  code. A file does not need a comment announcing each region.
- A comment earns its place only when it captures something the code can't: a
  non-obvious decision, a gotcha or workaround, why a value is what it is, or a
  link to a spec or issue.
- Prefer self-documenting names and small functions over explanatory comments.
- Keep doc comments minimal: a one-line purpose on an exported type or function is
  plenty; don't write JSDoc that just repeats the signature.
- When in doubt, leave the comment out.

## Writing

- No em dashes (U+2014) in generated content: docs, comments, commit messages,
  READMEs, specs. They read as AI-generated.
- Use a hyphen for `term - description` separators; rephrase prose with commas,
  parentheses, or a colon. Avoid en dashes and the ellipsis character too.
