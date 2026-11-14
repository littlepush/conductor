"""Program entry: the PyInstaller build points here."""

from __future__ import annotations

import argparse

from conductor import __version__


def main() -> int:
    """CLI entry: only the version for now; more commands arrive as planned."""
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

    print("conductor is still in development; wait for a later release.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
