"""Root command-line entry point."""

from __future__ import annotations

import argparse

from conductor import __version__


def main() -> int:
    """Print command help or the installed version."""
    parser = argparse.ArgumentParser(
        prog="conductor",
        description="Chain multiple agents into workflows that deliver the user's task.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"conductor {__version__}",
    )
    parser.parse_args()

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
