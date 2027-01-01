"""Rebuilding production from its public record, on synthetic surveys and throwaway stores."""

import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import mlflow
import pandas as pd
import pytest
from conftest import FakeSource
from test_pipeline import _make_synthetic_admin2

from dtm_sentinel import approved, audit, baseline, drift, pipeline, silver, train
from dtm_sentinel.ingest import ingest

POLICY = Path(__file__).parents[1] / "policy.toml"


def day(rnd: int) -> date:
    return date(2020, 1, 1) + timedelta(days=60 * rnd)


@pytest.fixture(scope="module")
def office(tmp_path_factory):
    """The owner's machine: two approved versions, one published round and the record."""
    root = tmp_path_factory.mktemp("office")
    ingest(FakeSource(_make_synthetic_admin2()), root / "state.json", root / "data" / "bronze")
    silver.build(root / "data" / "bronze", root / "data" / "silver", root / "lineage.json")
    baseline.build(root / "data" / "silver", root / "data" / "gold", POLICY, root / "baseline.json")
    train.connect(root)
    for last in (8, 9):
        train.train(root / "data" / "silver", POLICY, {"git_commit": "abc"}, day(last))
        train.promote()
    record = approved.write(root / "approved.json")
    model, version, until = drift.production()
    made = approved.made_with(model, record, root / "lineage.json")
    drift.check(root / "data" / "gold", model, version, until, root / "reports", root / "log", made)
    yield root
    mlflow.set_tracking_uri(None)


def test_the_record_holds_no_survey_figures_or_area_names(office):
    text = (office / "approved.json").read_text("utf-8")
    for private in ("Alpha", "Northland", "NG001", "NGA001"):
        assert private not in text
    record = json.loads(text)
    assert record["production"]["version"] == "2" and record["previous"]["version"] == "1"
    assert record["production"]["data_until"] > record["previous"]["data_until"]


def test_reports_name_the_exact_model_and_data(office):
    saved = json.loads((office / "reports" / "series-a" / "round-010.json").read_text("utf-8"))
    record = approved.read(office / "approved.json")
    lineage = json.loads((office / "lineage.json").read_text("utf-8"))
    assert saved["made_with"]["model"]["fingerprint"] == record["production"]["fingerprint"]
    assert saved["made_with"]["input_data_fingerprint"] == lineage["bronze"]["fingerprint"]


def test_a_clean_machine_repeats_the_checks_and_rolls_back(office, tmp_path):
    data = office / "data"
    record = approved.read(office / "approved.json")
    found = approved.drill(
        record, data / "silver", data / "gold", POLICY, office / "reports", tmp_path / "s"
    )
    assert found.differences == [] and found.published_flags >= 1
    assert (found.production, found.rolled_back_to) == ("2", "1")


def test_corrected_history_stops_recovery_instead_of_replacing_the_model(office, tmp_path):
    folder = tmp_path / "silver"
    shutil.copytree(office / "data" / "silver", folder)
    for name in ("idp", "idp_reason"):
        table = pd.read_parquet(folder / f"{name}.parquet")
        table.loc[table["round"] == 5, "idps"] *= 2
        table.to_parquet(folder / f"{name}.parquet")
    train.connect(tmp_path)
    with pytest.raises(train.ModelError, match="not approved version"):
        approved.restore(approved.read(office / "approved.json"), folder, POLICY)
    with pytest.raises(drift.DriftError):
        drift.production()


def test_a_failure_never_leaves_the_older_version_in_charge(office, tmp_path):
    record = approved.read(office / "approved.json")
    record["production"]["fingerprint"] = "0" * 64  # only production no longer matches
    train.connect(tmp_path)
    with pytest.raises(train.ModelError, match="not approved version 2"):
        approved.restore(record, office / "data" / "silver", POLICY)
    with pytest.raises(drift.DriftError):
        drift.production()


def test_an_older_version_that_cannot_be_rebuilt_does_not_stop_production(office, tmp_path, capsys):
    record = approved.read(office / "approved.json")
    record["previous"]["rule"]["wobbles"] = 9.0  # approved under an earlier rule
    train.connect(tmp_path)
    problem = approved.restore(record, office / "data" / "silver", POLICY)
    assert "rollback has no target" in problem and "WARNING" in capsys.readouterr().out
    assert drift.production()[1] == "2"


def test_a_report_recognises_a_model_by_content_not_by_number(office):
    class Other:
        limits = {"wobbles": 2.5, "min_people": 500, "min_wobble": 0.05}
        wobbles = pd.DataFrame(
            {"operation": ["A"], "admin_level": [2], "admin_code": ["x"], "wobble": [0.5]}
        )

        def unwrap_python_model(self):
            return self

    record = approved.read(office / "approved.json")
    made = approved.made_with(Other(), record, office / "lineage.json")
    assert "version" not in made["model"] and made["model"]["fingerprint"]


def test_a_changed_rule_stops_recovery(office, tmp_path):
    changed = tmp_path / "policy.toml"
    changed.write_text(POLICY.read_text("utf-8").replace("wobbles = 2.5", "wobbles = 3.0"), "utf-8")
    entry = approved.read(office / "approved.json")["production"]
    with pytest.raises(train.ModelError, match="used the rule"):
        approved.rebuild(entry, office / "data" / "silver", changed)


def test_the_pipeline_recovers_the_approved_model_and_never_trains_a_stand_in(
    office, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    source = FakeSource(_make_synthetic_admin2(range(1, 12)))  # a new round has appeared

    def run(record: Path, name: str) -> pipeline.PipelineResult:
        return pipeline.run_pipeline(
            data_dir=tmp_path / name / "data",
            outputs_dir=tmp_path / name,
            mlflow_dir=tmp_path / name / "mlflow",
            policy_path=POLICY,
            source=source,
            record_path=record,
        )

    with pytest.raises(train.ModelError, match="--bootstrap"):
        run(tmp_path / "missing.json", "a")
    assert not (tmp_path / "a" / "reports").exists()

    # The synthetic jump sits in the newest round, so rounds 1 to 9 are unchanged.
    result = run(office / "approved.json", "b")
    assert result.bootstrapped_model is None
    saved = json.loads((tmp_path / "b" / "reports" / "series-a" / "round-011.json").read_text())
    assert saved["model_version"] == "2" and saved["made_with"]["model"]["fingerprint"]
    assert audit.read(tmp_path / "b" / "audit" / "events.jsonl")[0]["model_version"] == "2"
