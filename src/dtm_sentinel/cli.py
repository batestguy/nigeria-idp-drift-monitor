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
    cmd = commands.add_parser("drift", help="check the newest rounds and open flags for review")
    cmd.add_argument("--gold-dir", type=Path, default=Path("data/gold"))
    cmd.add_argument("--reports-dir", type=Path, default=Path("reports"))
    cmd.add_argument("--log", type=Path, default=Path("audit/events.jsonl"))
    cmd = commands.add_parser("pending", help="list flags waiting for a reviewer")
    cmd.add_argument("--log", type=Path, default=Path("audit/events.jsonl"))
    cmd = commands.add_parser("review", help="confirm, dismiss or annotate a flag")
    cmd.add_argument("alert_id", help="a flag ID, as `pending` lists them")
    choice = cmd.add_mutually_exclusive_group(required=True)
    choice.add_argument("--confirm", action="store_true", help="the change is real")
    choice.add_argument("--dismiss", action="store_true", help="a false alarm")
    choice.add_argument("--note", action="store_true", help="add a remark, no decision")
    cmd.add_argument("--reviewer", required=True, help="who is deciding")
    cmd.add_argument("--reason", required=True, help="why, in a sentence")
    cmd.add_argument("--no-commit", action="store_true", help="write the event but do not commit")
    cmd.add_argument("--log", type=Path, default=Path("audit/events.jsonl"))
    cmd = commands.add_parser("serve", help="serve read-only drift status and pending reviews")
    cmd.add_argument("--host", default="127.0.0.1")
    cmd.add_argument("--port", type=int, default=8000)
    cmd.add_argument("--reports-dir", type=Path, default=Path("reports"))
    cmd.add_argument("--log", type=Path, default=Path("audit/events.jsonl"))
    cmd.add_argument("--state", type=Path, default=Path("state/latest_round.json"))
    cmd.add_argument("--lineage", type=Path, default=Path("lineage.json"))
    cmd = commands.add_parser(
        "pipeline", help="run ingest, silver, baseline, model bootstrap if needed, and drift"
    )
    cmd.add_argument("--data-dir", type=Path, default=Path("data"))
    cmd.add_argument("--outputs-dir", type=Path, default=Path("."))
    cmd.add_argument("--seed-dir", type=Path, default=None)
    cmd.add_argument("--mlflow-dir", type=Path, default=Path("."))
    cmd.add_argument("--policy", type=Path, default=Path("policy.toml"))
    cmd.add_argument(
        "--only-if-new-round",
        action="store_true",
        help="check admin 0 against state first and exit early if no new round exists",
    )
    cmd = commands.add_parser("site", help="build a static HTML/JSON status page for GitHub Pages")
    cmd.add_argument("--out-dir", type=Path, default=Path("_site"))
    cmd.add_argument("--reports-dir", type=Path, default=Path("reports"))
    cmd.add_argument("--log", type=Path, default=Path("audit/events.jsonl"))
    cmd.add_argument("--state", type=Path, default=Path("state/latest_round.json"))
    cmd.add_argument("--lineage", type=Path, default=Path("lineage.json"))
    cmd = commands.add_parser("notify", help="send an ntfy alert for pending flags or a failure")
    cmd.add_argument("--log", type=Path, default=Path("audit/events.jsonl"))
    cmd.add_argument("--site-url", default=None)
    cmd.add_argument("--failure", default=None, help="send a failure alert with this message")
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
        "drift": _drift,
        "pending": _pending,
        "review": _review,
        "serve": _serve,
        "pipeline": _pipeline,
        "site": _site,
        "notify": _notify,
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


def _drift(args: argparse.Namespace) -> int:
    from dtm_sentinel import audit, drift, train  # here: importing MLflow takes seconds

    try:
        train.connect()
        model, version, until = drift.production()
        reports = drift.check(args.gold_dir, model, version, until, args.reports_dir, args.log)
    except (drift.DriftError, train.ModelError, audit.AuditError) as exc:
        print(f"STOPPED: no report written, no flag opened.\n{exc}", file=sys.stderr)
        return EXIT_INVALID_DATA
    for r in reports:
        a = r.areas
        print(
            f"{r.operation}, round {r.round}: {a['flagged']} flagged ({len(r.opened)} new), "
            f"{len(r.went_quiet)} went quiet, {len(r.cause_changed)} changed main cause, "
            f"{a['not_scored']} not judged"
        )
        for warning in r.warnings:
            print(f"WARNING {warning}")
    print(f"Reports written to {args.reports_dir}; flags waiting: `dtm-sentinel pending`.")
    return EXIT_OK


def _pending(args: argparse.Namespace) -> int:
    from dtm_sentinel import audit

    try:
        events = audit.read(args.log)
    except audit.AuditError as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return EXIT_INVALID_DATA
    details = audit.opened(events)
    waiting = [key for key, state in audit.states(events).items() if state == audit.PENDING]
    for key in waiting:
        d = details[key]
        print(f"{key}  {d['area']}: {d['prev_idps']:,} to {d['idps']:,} (score {d['score']:+.1f})")
    print(f"{len(waiting)} flag(s) waiting for review.")
    return EXIT_OK


def _review(args: argparse.Namespace) -> int:
    from dtm_sentinel import audit

    status = audit.CONFIRMED if args.confirm else audit.DISMISSED if args.dismiss else None
    try:
        state = audit.review(args.alert_id, status, args.reviewer, args.reason, args.log)
    except audit.AuditError as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return EXIT_INVALID_DATA
    what = "note added" if status is None else state
    print(f"{args.alert_id}: {what}, recorded in {args.log}.")
    if not args.no_commit:
        failed = audit.commit(args.alert_id, what, args.log)
        if failed:
            print(f"WARNING recorded but not committed; commit {args.log} by hand.\n{failed}")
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


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from dtm_sentinel import serve

    app = serve.create_app(
        reports_dir=args.reports_dir,
        log_path=args.log,
        state_path=args.state,
        lineage_path=args.lineage,
    )
    uvicorn.run(app, host=args.host, port=args.port)
    return EXIT_OK


def _pipeline(args: argparse.Namespace) -> int:
    from dtm_sentinel import audit, drift, pipeline, train

    try:
        pipeline.run_pipeline(
            data_dir=args.data_dir,
            outputs_dir=args.outputs_dir,
            seed_dir=args.seed_dir,
            mlflow_dir=args.mlflow_dir,
            policy_path=args.policy,
            only_if_new_round=args.only_if_new_round,
        )
    except (
        ContractError,
        GateError,
        SilverError,
        baseline.BaselineError,
        drift.DriftError,
        train.ModelError,
        audit.AuditError,
    ) as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return EXIT_INVALID_DATA
    except SourceError as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return EXIT_SOURCE_FAILED
    return EXIT_OK


def _site(args: argparse.Namespace) -> int:
    from dtm_sentinel import serve, site

    try:
        summary = site.build_site(
            reports_dir=args.reports_dir,
            log_path=args.log,
            state_path=args.state,
            lineage_path=args.lineage,
            out_dir=args.out_dir,
        )
    except serve.ServeDataError as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return EXIT_INVALID_DATA
    print(
        f"Static status site written to {summary['out_dir']} "
        f"({summary['state_pages']} state pages, {summary['pending_reviews']} pending)."
    )
    return EXIT_OK


def _notify(args: argparse.Namespace) -> int:
    import os

    from dtm_sentinel import audit, notify

    try:
        if args.failure is not None:
            notify.notify_failure(args.failure)
        else:
            notify.notify_pending(
                args.log,
                site_url=args.site_url or os.environ.get("DTM_SITE_URL"),
            )
    except audit.AuditError as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return EXIT_INVALID_DATA
    except notify.NotifyError as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return EXIT_SOURCE_FAILED
    return EXIT_OK
