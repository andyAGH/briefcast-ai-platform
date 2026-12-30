"""Command-line entry point for BriefCast AI."""

import argparse

from . import __version__


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="briefcast", description="BriefCast AI personal audio briefings"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("mode", nargs="?", choices=["daily", "preview"])
    args = parser.parse_args()
    if args.mode:
        from briefcast.preview.draft import run

        run(args.mode)
        return
    parser.print_help()


if __name__ == "__main__":
    main()
