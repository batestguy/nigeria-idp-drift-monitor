"""Command line entry point."""

import argparse
import sys
from datetime import date
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from dtm_sentinel import baseline
from dtm_sentinel.contract import ContractError
from dtm_sentinel.ingest import GateError, ingest
from dtm_sentinel.silver import SilverError, build
from dtm_sentinel.source import DtMSource, SourceError

EXIT_OK, EXIT_INVALID_DATA, EXIT_SOURCE_FAILED = 0, 1, 3  # argparse itself uses 2


def main(argv: list[str] | None = None) -> int:
    # The Windows console cannot show some characters MLflow prints (an emoji after each
    # remote run); without this, printing one stops the program.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(prog="dtm-sentinel")
    commands = parser.add_subparsers(dest="command", required=True)
    cmd = commands.add_parser("ingest", help="fetch and validate new DTM rounds")
    cmd.add_argument("--full", action="store_true", help="fetch everything even if no round is new")
    cmd.add_argument("--state", type=Path, default=Path("state/latest_round.json"))
    cmd.add_argument("--data-dir", type=Path, default=Path("data/bronze"))
    cmd = commands.add_parser("silver", help="build the cleaned tables from the stored rounds")
    cmd.add_argument("--data-dir", type=Path, default=Path("data/bronze"))
    cmd.add_argument("--out-dir", type=Path, default=Path("data/silver"))
    cmd.add_argument("--lineage", type=Path, default=Path("lineage.json"))
    cmd = commands.add_parser("baseline", help="score changes against each area's own past")
    cmd.add_argument("--silver-dir", type=Path, default=Path("data/silver"))
    cmd.add_argument("--out-dir", type=Path, default=Path("data/gold"))
    cmd.add_argument("--policy", type=Path, default=Path("policy.toml"))
    cmd.add_argument("--report", type=Path, default=Path("baseline.json"))
    cmd = commands.add_parser("train", help="fit and register a new model version")
    cmd.add_argument("--until", type=date.fromisoformat, help="use only rounds up to YYYY-MM-DD")
    cmd.add_argument("--silver-dir", type=Path, default=Path("data/silver"))
    cmd.add_argument("--policy", type=Path, default=Path("policy.toml"))
    cmd.add_argument(
        "--databricks", action="store_true", help="also copy the run to Databricks (no model file)"
    )
    commands.add_parser(
        "mirror", help="copy runs Databricks lacks: settings, scores and tags, no model file"
    )
    cmd = commands.add_parser("promote", help="put a model version into production")
    cmd.add_argument("version", nargs="?", help="version number (default: the candidate)")
    commands.add_parser("rollback", help="put the previous production version back")
    commands.add_parser("models", help="list the registered model versions")
    args = parser.parse_args(argv)
    run = {
        "ingest": _ingest,
        "silver": _silver,
        "baseline": _baseline,
        "train": _model,
        "mirror": _model,
        "promote": _model,
        "rollback": _model,
        "models": _model,
    }
    return run[args.command](args)


def _baseline(args: argparse.Namespace) -> int:
    try:
        report = baseline.build(args.silver_dir, args.out_dir, args.policy, args.report)
    except baseline.BaselineError as exc:
        print(f"STOPPED: gold tables not written.\n{exc}", file=sys.stderr)
        return EXIT_INVALID_DATA
    for row in report["recent_alerts"]:
        print(
            f"{row['operation']}, admin {row['admin_level']}: {row['alerts_per_round']:.1f} alerts "
            f"per round out of {row['scored_per_round']:.0f} areas (last {row['rounds']} rounds)"
        )
    if report["backtest_winner"] != report["expected_value_method"]:
        print(
            f"WARNING the backtest now prefers {report['backtest_winner']!r}, but scores use "
            f"{report['expected_value_method']!r}: review docs/threshold-policy.md"
        )
    return EXIT_OK


def _model(args: argparse.Namespace) -> int:
    from dtm_sentinel import mirror, train  # here, because importing MLflow takes seconds

    try:
        train.connect()
        if args.command == "train":
            version = train.train(args.silver_dir, args.policy, train.provenance(), args.until)
            print(f"Registered version {version} as candidate.")
        if args.command == "mirror" or (args.command == "train" and args.databricks):
            return _mirror(mirror)
        elif args.command == "promote":
            print(f"Production is now version {train.promote(args.version)}.")
        elif args.command == "rollback":
            print(f"Production is back to version {train.rollback()}.")
        elif args.command == "models":
            for row in train.versions():
                print(f"version {row['version']}: data up to {row['until']} {row['aliases']}")
    except (train.ModelError, baseline.BaselineError) as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return EXIT_INVALID_DATA
    return EXIT_OK


def _mirror(mirror: Any) -> int:
    """A failed copy leaves the local version as it is; `mirror` can be run again later."""
    load_dotenv(".env")  # DATABRICKS_HOST and DATABRICKS_TOKEN
    try:
        sent = mirror.mirror()
    except mirror.train.ModelError as exc:
        print(f"Local runs are unchanged; the copy to Databricks failed.\n{exc}", file=sys.stderr)
        return EXIT_SOURCE_FAILED
    print(f"Copied {len(sent)} run(s) to Databricks ({mirror.EXPERIMENT}); no model file sent.")
    return EXIT_OK


def _silver(args: argparse.Namespace) -> int:
    try:
        lineage = build(args.data_dir, args.out_dir, args.lineage)
    except SilverError as exc:
        print(f"STOPPED: silver tables not written.\n{exc}", file=sys.stderr)
        return EXIT_INVALID_DATA
    for name, table in lineage["silver"].items():
        print(f"{name}: {table['rows']} rows")
    print(f"Rounds with more than one version: {len(lineage['bronze']['corrected_rounds'])}")
    return EXIT_OK


def _ingest(args: argparse.Namespace) -> int:
    load_dotenv(".env")
    try:
        result = ingest(DtMSource(), args.state, args.data_dir, full=args.full)
    except (ContractError, GateError) as exc:
        print(f"STOPPED: the data failed validation; nothing was saved.\n{exc}", file=sys.stderr)
        return EXIT_INVALID_DATA
    except SourceError as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return EXIT_SOURCE_FAILED

    if result.checked_only:
        print("No new round.")
        return EXIT_OK
    for op, found in result.new_rounds.items():
        print(f"{op}: {len(found)} new round(s), latest {found[-1]}")
    for snap in result.corrected:
        print(f"CORRECTED by the source: {snap.series} round {snap.round}, admin {snap.level}")
    print("Rows fetched: " + ", ".join(f"admin {lvl}: {n}" for lvl, n in result.rows.items()))
    for issue in result.warnings:
        print(f"WARNING [{issue.gate}] {issue.detail}")
    print(f"Files saved to {args.data_dir}: {result.files_saved}")
    return EXIT_OK
