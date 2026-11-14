"""Development-only CLI entry point for the Autonomous Migration Campaign Runner & Dashboard."""

import argparse
import sys

from .cli_handler import handle_campaign, register_campaign_subparser


def create_campaign_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m devtools.campaign",
        description="Internal Development-Only Autonomous Migration Campaign Runner & Dashboard.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    register_campaign_subparser(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    # Support both `python -m devtools.campaign run ...` and `python -m devtools.campaign campaign run ...`
    if raw_args and raw_args[0] != "campaign" and not raw_args[0].startswith("-"):
        raw_args = ["campaign", *raw_args]
    elif not raw_args or raw_args[0] in ("-h", "--help"):
        raw_args = ["campaign", "--help"]

    parser = create_campaign_parser()
    args = parser.parse_args(raw_args)
    return handle_campaign(args)


if __name__ == "__main__":
    sys.exit(main())
