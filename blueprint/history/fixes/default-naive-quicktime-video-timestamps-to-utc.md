# Fix: Default naive QuickTime video timestamps to UTC

**Type:** Fix
**Status:** verified
**Branch:** fix/default-naive-quicktime-video-timestamps-to-utc

## The problem

Feature 2 keeps naive `QuickTime:CreateDate`, `QuickTime:MediaCreateDate`,
and `QuickTime:TrackCreateDate` values on videos as wall-clock time unless the
caller passes `assume_video_utc=True`. `project-plan.md` now requires the
opposite: these tags are UTC by default, and `--assume-video-local` opts out.

Evidence (read-only `/check` on 2026-12-06, 15,813 real files): 1,616 of 1,636
videos resolved from these tags were phone recordings storing UTC, so the
current default names them exactly 8 hours early.

Where: `src/exif_renamer/capture.py` (`ASSUME_UTC_TAGS`, `_metadata_time`,
`resolve_capture`, `resolve_captures`) and `tests/test_capture.py`.

## The fix

- Replace the keyword parameter `assume_video_utc: bool = False` with
  `assume_video_local: bool = False` on `resolve_capture` and
  `resolve_captures`. There is no CLI or other caller yet, so no compatibility
  alias is kept.
- Naive values of those three tags on videos convert from UTC to local time
  unless `assume_video_local=True`, which keeps their wall-clock time.
- Rename `ASSUME_UTC_TAGS` to `NAIVE_UTC_VIDEO_TAGS` and update its comment.

Must not change:

- `Keys:CreationDate` and any value with an explicit offset (wall clock kept).
- `Z` values (always converted to local).
- Other naive values: photo EXIF/XMP tags, `QuickTime:DateTimeOriginal`, and
  `EXIF:DateTimeOriginal` on videos stay wall-clock under either setting.
- `QuickTime:CreationDate` still requires an explicit zone.
- Priority order, `fallback_mtime`, error handling, and `CaptureInfo` fields.

## Build steps

- [x] 1. **Flip the naive QuickTime default** - Apply the parameter, constant,
  and logic change in `capture.py` and update the tests: a naive camera-style
  `QuickTime:CreateDate` converts to local by default and stays wall-clock with
  `assume_video_local=True`; track dates behave the same; photos and other
  naive tags are unaffected by the flag; Keys/offset/`Z` behavior unchanged.
  **Done when:** `uv run pytest` passes, and a read-only rerun of the real-data
  comparison shows the 1,457 `Other_Phone_Videos` and 145 `Old_Phone_Videos`
  files previously off by exactly 8 hours now match their filename times, with
  `Keys:CreationDate` results unchanged.

## Verify

- `uv run pytest`
- Read-only rerun of the comparison script against
  `/Users/jamie/Documents/Old_Phone_Videos` and
  `/Users/jamie/Documents/Other_Phone_Videos`: the exactly-8-hour bucket
  disappears; with `assume_video_local=True` it returns, confirming the
  opt-out.
- `uv build`

## Notes

- `blueprint/project-plan.md` and the regenerated
  `blueprint/context/project-overview.md` are already updated in the working
  tree and land in this fix's commit.
- `build-plan.md` stays unchanged; item 2 keeps its historical wording.


<!-- blueprint:completion {"schemaVersion":2,"specBytes":2949,"specSha256":"5c216df95635d359c1e449ec160c9971971306cdb830f24634f527e472bdf3e5","branch":"refs/heads/fix/default-naive-quicktime-video-timestamps-to-utc","head":"a08624e87656da453a9b23bc181459bff6557dd3","baseRef":"refs/heads/main","baseCommit":"a08624e87656da453a9b23bc181459bff6557dd3","sourceTree":"ba04144d352c8024c8589ac574d5fbe38f083395","landing":"local-merge","absentOptional":[]} -->

## Try it now

Run or do (machine timezone UTC+8, such as Taipei):

```bash
uv run python -c '
from pathlib import Path
from exif_renamer.capture import resolve_capture
r = {"QuickTime:CreateDate": "2026:05:03 06:30:25"}
print(resolve_capture(Path("a.mp4"), "video", r).capture_time)
print(resolve_capture(Path("a.mp4"), "video", r, assume_video_local=True).capture_time)
'
```

Expected:

```text
2026-05-03 14:30:25
2026-05-03 06:30:25
```

This proves: a naive `QuickTime:CreateDate` converts from UTC to local time by
default, and `assume_video_local=True` keeps its wall-clock time.
