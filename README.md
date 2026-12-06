# exif-renamer

A command-line tool that renames photo files based on their EXIF metadata.

> Work in progress. Scope and naming rules are still being planned.

## Requirements

- Python 3.13
- [uv](https://docs.astral.sh/uv/)

## Usage

```bash
uv sync
uv run exif-renamer
```

## Development

| Task | Command |
| --- | --- |
| Sync environment | `uv sync` |
| Run the CLI | `uv run exif-renamer` |
| Build | `uv build` |
| Run tests | `uv run pytest` |
