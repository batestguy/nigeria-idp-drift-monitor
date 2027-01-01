"""End-to-end pipeline runner for container and local one-command execution.

Seeds committed public outputs into a separate writable folder when needed, skips live fetching
when no DTM API key is set, and otherwise runs:
ingest -> silver -> baseline -> production model -> drift.

With an empty model store the production model is rebuilt from `models/approved.json` and must
match it exactly (`approved.py`). Training a brand-new starter model is a separate, explicit
choice (`bootstrap=True`), meant for a first setup or a demo, never for recovery.
"""

import os
import platform
import shutil
from dataclasses import dataclass
from datetime import date, timedelta
from importlib.metadata import version as installed
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from dtm_sentinel import approved, baseline, contract, drift, rounds, silver, train
from dtm_sentinel.ingest import ingest
from dtm_sentinel.source import DtMSource, Source


@dataclass(frozen=True)
class PipelineResult:
    skipped_ingest: bool
    checked_only: bool = False
    reports_checked: int = 0
    flags_opened: int = 0
    bootstrapped_model: str | None = None


def _seed_outputs(outputs_dir: Path, seed_dir: Path | None) -> None:
    """Copy committed public outputs into `outputs_dir` once if they are not already there."""
    outputs_dir.mkdir(parents=True, exist_ok=True)
    if seed_dir is None or seed_dir.resolve() == outputs_dir.resolve():
        return
    for name in ("reports", "audit", "state"):
        src = seed_dir / name
        dst = outputs_dir / name
        if src.exists() and not dst.exists():
            shutil.copytree(src, dst)
    src_lineage = seed_dir / "lineage.json"
    dst_lineage = outputs_dir / "lineage.json"
    if src_lineage.exists() and not dst_lineage.exists():
        shutil.copy2(src_lineage, dst_lineage)


def _bootstrap_cutoff(silver_dir: Path) -> date | None:
    """Pick a cutoff just before the earliest series' newest round so drift flags new rounds."""
    idp = pd.read_parquet(silver_dir / "idp.parquet", columns=["operation", "reporting_date"])
    if idp.empty:
        return None
    max_dates = idp.groupby("operation")["reporting_date"].max()
    earliest_newest = date.fromisoformat(str(max_dates.min())[:10])
    return earliest_newest - timedelta(days=1)


def _ensure_production_model(
    mlflow_dir: Path, silver_dir: Path, policy_path: Path, record_path: Path, bootstrap: bool
) -> tuple[object, str, str, str | None]:
    """Load the production model; in an empty store, rebuild the approved one or stop."""
    mlflow_dir.mkdir(parents=True, exist_ok=True)
    train.connect(mlflow_dir)
    try:
        model, version, until = drift.production()
        return model, version, until, None
    except drift.DriftError:
        pass

    if not bootstrap:
        record = approved.read(record_path)
        if record is None:
            raise train.ModelError(
                f"no model is in production and there is no {record_path} to rebuild it from; "
                "use --bootstrap only for a first setup or a demo"
            )
        approved.restore(record, silver_dir, policy_path)
        model, version, until = drift.production()
        print(f"Rebuilt approved model version {version}; its fingerprint matches the record.")
        return model, version, until, None

    made_from = {
        "source": "pipeline-bootstrap",
        "dtmapi_version": installed("dtmapi"),
        "python_version": platform.python_version(),
    }
    cutoff = _bootstrap_cutoff(silver_dir)
    try:
        new_version = train.train(silver_dir, policy_path, made_from, cutoff)
    except train.ModelError:
        new_version = train.train(silver_dir, policy_path, made_from, None)
    train.promote(new_version)
    model, version, until = drift.production()
    return model, version, until, version


def run_pipeline(
    data_dir: Path = Path("data"),
    outputs_dir: Path = Path("."),
    seed_dir: Path | None = None,
    mlflow_dir: Path = Path("."),
    policy_path: Path = Path("policy.toml"),
    source: Source | None = None,
    *,
    only_if_new_round: bool = False,
    record_path: Path = approved.RECORD,
    bootstrap: bool = False,
) -> PipelineResult:
    """Run the full pipeline end to end, or skip fetching cleanly when no API key is set."""
    _seed_outputs(outputs_dir, seed_dir)

    if source is None:
        load_dotenv(".env")
        if not os.environ.get("DTMAPI_SUBSCRIPTION_KEY", "").strip():
            print(
                "DTMAPI_SUBSCRIPTION_KEY is not set; skipping live ingest "
                "and serving existing reports."
            )
            return PipelineResult(skipped_ingest=True)
        src: Source = DtMSource()
    else:
        src = source

    bronze_dir = data_dir / "bronze"
    silver_dir = data_dir / "silver"
    gold_dir = data_dir / "gold"
    state_path = outputs_dir / "state" / "latest_round.json"
    lineage_path = outputs_dir / "lineage.json"
    baseline_report = outputs_dir / "baseline.json"
    reports_dir = outputs_dir / "reports"
    log_path = outputs_dir / "audit" / "events.jsonl"

    if only_if_new_round:
        known_state = rounds.load_state(state_path)
        national = contract.validate(src.fetch(0), 0)
        if national.empty:
            raise contract.ContractError("admin 0: the API returned no rows")
        latest = rounds.latest_rounds(national)
        vanished = sorted(
            op
            for op, mark in known_state.items()
            if op not in latest or latest[op].round < mark.round
        )
        if vanished:
            raise contract.ContractError(f"survey rounds no longer in the API, series: {vanished}")
        if not rounds.operations_with_new_rounds(latest, known_state):
            print("No new round.")
            return PipelineResult(skipped_ingest=False, checked_only=True)

    ingested = ingest(src, state_path, bronze_dir)
    silver.build(bronze_dir, silver_dir, lineage_path)
    baseline.build(silver_dir, gold_dir, policy_path, baseline_report)

    model, version, until, bootstrapped = _ensure_production_model(
        mlflow_dir, silver_dir, policy_path, record_path, bootstrap
    )
    record = None if bootstrapped else approved.read(record_path)
    made_with = approved.made_with(version, record, lineage_path)
    reports = drift.check(gold_dir, model, version, until, reports_dir, log_path, made_with)
    flags_opened = sum(len(r.opened) for r in reports)
    if bootstrapped is not None:
        print(f"Bootstrapped and promoted model version {bootstrapped} (data up to {until}).")
    for report in reports:
        print(
            f"{report.operation}, round {report.round}: "
            f"{report.areas['flagged']} flagged ({len(report.opened)} new), "
            f"{len(report.went_quiet)} went quiet."
        )
    return PipelineResult(
        skipped_ingest=False,
        checked_only=ingested.checked_only,
        reports_checked=len(reports),
        flags_opened=flags_opened,
        bootstrapped_model=bootstrapped,
    )
