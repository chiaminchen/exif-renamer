import sys


def main() -> None:
    from exif_renamer.cli import main as cli_main

    sys.exit(cli_main())
