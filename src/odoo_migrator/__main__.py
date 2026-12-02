"""Module entrypoint allowing `python -m odoo_migrator` execution."""

import sys

from odoo_migrator.web import main

if __name__ == "__main__":
    sys.exit(main())
