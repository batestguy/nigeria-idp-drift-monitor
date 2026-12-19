"""Command line entry point."""

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from dtm_sentinel.contract import ContractError
from dtm_sentinel.ingest import GateError, ingest
from dtm_sentinel.source import DtMSource, SourceError

EXIT_OK, EXIT_INVALID_DATA, EXIT_SOURCE_FAILED = 0, 1, 3  # argparse itself uses 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dtm-sentinel")
    commands = parser.add_subparsers(dest="command", required=True)
    cmd = commands.add_parser("ingest", help="fetch and validate new DTM rounds")
    cmd.add_argument("--full", action="store_true", help="fetch the whole history again")
    cmd.add_argument("--state", type=Path, default=Path("state/latest_round.json"))
    cmd.add_argument("--data-dir", type=Path, default=Path("data/incoming"))
    args = parser.parse_args(argv)

    load_dotenv(".env")
    try:
        result = ingest(DtMSource(), args.state, args.data_dir, full=args.full)
    except (ContractError, GateError) as exc:
        print(f"STOPPED: the data failed validation; nothing was saved.\n{exc}", file=sys.stderr)
        return EXIT_INVALID_DATA
    except SourceError as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return EXIT_SOURCE_FAILED

    if result.folder is None:
        print("No new round.")
        return EXIT_OK
    for op, found in result.new_rounds.items():
        print(f"{op}: {len(found)} new round(s), latest {found[-1]}")
    print("Rows: " + ", ".join(f"admin {lvl}: {n}" for lvl, n in result.rows.items()))
    for issue in result.warnings:
        print(f"WARNING [{issue.gate}] {issue.detail}")
    print(f"Saved to {result.folder}")
    return EXIT_OK
