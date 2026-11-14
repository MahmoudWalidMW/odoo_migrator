"""Module execution entry point for `python -m devtools.campaign`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
