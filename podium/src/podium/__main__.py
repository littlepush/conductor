"""The program entry of `python -m podium` (PyInstaller packaging also points here)."""

import sys

from podium.cli import main

if __name__ == "__main__":
    sys.exit(main())
