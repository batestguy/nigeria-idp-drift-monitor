"""Offline tests for the end-to-end pipeline runner (`dtm_sentinel.pipeline`)."""

import shutil
from datetime import date, timedelta
from pathlib import Path

import mlflow
import pandas as pd
import pytest
from conftest import FakeSource

from dtm_sentinel import audit, cli, pipeline, train

POLICY = Path(__file__).parents[1] / "policy.toml"


def _make_synthetic_admin2(rounds: range = range(1, 11)) -> pd.DataFrame:
    """Synthetic v3 Admin 2 table with a clear jump in the final round."""
    rows = []
    for rnd in rounds:
        when = date(2020, 1, 1) + timedelta(days=60 * rnd)
        for a1, p1, a2, p2, base in (
            ("Northland", "NGA001", "Alpha", "NGA001001", 10000),
            ("Northland", "NGA001", "Beta", "NGA001002", 5000),
        ):
            if a2 == "Alpha" and rnd == max(rounds):
                total = 20000
            else:
                total = base + (500 if rnd % 2 else 0)
            rows.append(
                {
                    "id": len(rows) + 1000 * rnd,
                    "operation": "Series A",
                    "admin0Name": "Nigeria",
                    "admin0Pcode": "NGA",
                    "admin1Name": a1,
                    "admin1Pcode": p1,
                    "admin2Name": a2,
                    "admin2Pcode": p2,
                    "numPresentIdpInd": total,
                    "reportingDate": f"{when.isoformat()}T00:00:00",
                    "yearReportingDate": when.year,
                    "monthReportingDate": when.month,
                    "roundNumber": rnd,
                    "displacementReason": "Conflict",
                    "numberMales": float(total // 2),
                    "numberFemales": float(total - total // 2),
                    "idpOriginAdmin1Name": "Not available",
                    "idpOriginAdmin1Pcode": "Not available",
                    "assessmentType": "SA",
                }
            )
    return pd.DataFrame(rows)


@pytest.fixture(scope="session")
def empty_store(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("pipeline_mlflow") / "mlflow.db"
    mlflow.set_tracking_uri(f"sqlite:///{path.as_posix()}")
    mlflow.search_experiments()
    return path


def test_pipeline_without_api_key_seeds_outputs_and_skips_ingest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed = tmp_path / "seed"
    outputs = tmp_path / "outputs"
    (seed / "reports" / "series-a").mkdir(parents=True)
    (seed / "reports" / "series-a" / "round-001.json").write_text("{}", encoding="utf-8")
    (seed / "audit").mkdir(parents=True)
    (seed / "audit" / "events.jsonl").write_text("", encoding="utf-8")
    (seed / "state").mkdir(parents=True)
    (seed / "state" / "latest_round.json").write_text("{}", encoding="utf-8")
    (seed / "lineage.json").write_text("{}", encoding="utf-8")

    # Run inside an empty working directory so no real .env is picked up.
    workdir = tmp_path / "cwd"
    workdir.mkdir()
    monkeypatch.chdir(workdir)
    monkeypatch.delenv("DTMAPI_SUBSCRIPTION_KEY", raising=False)

    result = pipeline.run_pipeline(
        data_dir=tmp_path / "data",
        outputs_dir=outputs,
        seed_dir=seed,
        mlflow_dir=tmp_path / "mlflow",
        policy_path=POLICY,
    )
    assert result.skipped_ingest is True
    assert (outputs / "reports" / "series-a" / "round-001.json").exists()
    assert (outputs / "audit" / "events.jsonl").exists()
    assert (outputs / "state" / "latest_round.json").exists()
    assert (outputs / "lineage.json").exists()

    exit_code = cli.main(
        [
            "pipeline",
            "--data-dir",
            str(tmp_path / "data"),
            "--outputs-dir",
            str(outputs),
            "--seed-dir",
            str(seed),
            "--mlflow-dir",
            str(tmp_path / "mlflow"),
            "--policy",
            str(POLICY),
        ]
    )
    assert exit_code == 0


def test_pipeline_runs_end_to_end_and_is_idempotent_on_rerun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, empty_store: Path
) -> None:
    mlflow_dir = tmp_path / "mlflow"
    mlflow_dir.mkdir()
    shutil.copy(empty_store, mlflow_dir / "mlflow.db")
    monkeypatch.chdir(tmp_path)
    source = FakeSource(_make_synthetic_admin2())

    first = pipeline.run_pipeline(
        data_dir=tmp_path / "data",
        outputs_dir=tmp_path / "outputs",
        mlflow_dir=mlflow_dir,
        policy_path=POLICY,
        source=source,
    )
    assert first.skipped_ingest is False
    assert first.checked_only is False
    assert first.reports_checked == 1
    assert first.bootstrapped_model == "1"
    assert first.flags_opened >= 1

    log = tmp_path / "outputs" / "audit" / "events.jsonl"
    events_first = audit.read(log)
    assert any(e["event"] == "opened" for e in events_first)
    assert (tmp_path / "outputs" / "reports" / "series-a" / "round-010.json").exists()
    assert (tmp_path / "outputs" / "lineage.json").exists()
    assert (tmp_path / "outputs" / "baseline.json").exists()

    # Re-run with the same data: ingest detects no new round, and no duplicate flags open.
    train.connect(mlflow_dir)
    second = pipeline.run_pipeline(
        data_dir=tmp_path / "data",
        outputs_dir=tmp_path / "outputs",
        mlflow_dir=mlflow_dir,
        policy_path=POLICY,
        source=source,
    )
    assert second.skipped_ingest is False
    assert second.checked_only is True
    assert second.bootstrapped_model is None
    assert second.flags_opened == 0
    assert len(audit.read(log)) == len(events_first)
