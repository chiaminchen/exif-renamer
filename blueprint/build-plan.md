# Build Plan

High-level features for `exif-renamer`, ordered by dependency toward the
earliest usable end-to-end CLI slice. Implementation details live in each
`/feature` spec.

## Milestone 1 - Core Metadata Reading and Safe Single-Folder Renaming

- [x] 1. **pytest test harness** - Add `pytest` as a uv dev dependency, wire `uv run pytest` into the `AGENTS.md` Commands, and add a small example test so all following logic steps have an automated test gate.
- [x] 2. **ExifTool metadata reader and capture timestamp resolver** - Verify local `exiftool` availability, batch-extract photo and video metadata via `-@ -` stdin argfiles (including Apple `ContentIdentifier`), apply photo/video tag priority and timezone rules (including iPhone `Keys:CreationDate` and `--assume-video-utc`), flag files missing valid capture timestamps by default, and support opt-in `--fallback-mtime` fallback to local filesystem `mtime`.
- [ ] 3. **Pairing, collision sequencing, and idempotent rename planner** - Compute `YYYY-MM-DD_HHMMSS_NN.<ext>` targets with lowercase extensions (normalizing `.jpeg` to `.jpg`), Option A stem-based pairing (`RAW`+`JPG` and Live Photo `HEIC`/`JPG`+`MOV` with `ContentIdentifier` or 3-second timestamp alignment), same-stem extension collision handling, deterministic `_00` sequencing (with relative-path tie-breaking), and idempotent slot reservation for already-renamed files.
- [ ] 4. **Safe rename executor and CLI end-to-end flow** - Wire the `exif-renamer` CLI entry point, execute collision-safe two-phase in-place renames (handling macOS case-only renames and strict never-overwrite checks), support `--dry-run` preview mode, write a per-run rename log CSV to `~/Library/Logs/exif-renamer/` on real runs, warn about orphaned `.aae`/`.xmp` sidecars, and output clear rename, skipped-file, and sidecar-warning summaries.

## Milestone 2 - Recursive Scanning, Multi-Folder Consolidation, and Packaging Polish

- [ ] 5. **Recursive directory mode and filesystem edge-case hardening** - Add `-r` / `--recursive` subdirectory traversal with per-directory sequence scoping, safe skipping of hidden files, `._*` AppleDouble files, and symlinks, and reliable exit codes on partial errors.
- [ ] 6. **Multi-folder input, consolidation mode, and duplicate detection** - Support multiple source directories in the CLI (in-place per directory by default) and `-o` / `--output <dest>` consolidation mode (default move, optional `--copy`, preflight path validation and deduplication, source/destination overlap protection, exact file-size + SHA-256 duplicate skipping across `<dest>` and source batches, and cross-device safe temp-file transfers with timestamp preservation), with move and copy operations recorded in the rename log.
- [ ] 7. **Documentation and CLI packaging polish** - Write a complete `README.md` (covering `brew install exiftool`, in-place and consolidation usage, `--fallback-mtime`, supported formats, and safety rules) and finalize `pyproject.toml` metadata for clean `uv build` and local CLI installation.
