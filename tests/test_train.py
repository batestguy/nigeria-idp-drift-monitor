"""Model versions, on synthetic silver tables and a throwaway MLflow store."""

import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import mlflow
import pandas as pd
import pytest

from dtm_sentinel import baseline, cli, mirror, train

POLICY = Path(__file__).parents[1] / "policy.toml"
MADE_FROM = {"git_commit": "abc", "dvc_bronze_md5": "def"}
AREA = "NG001001"
# Round 9 is a jump. After it, refreshed limits are wider than limits frozen at round 8.
FIGURES = [10000, 11000] * 4 + [20000, 11000, 20000, 11000]


def day(rnd: int) -> date:
    return date(2020, 1, 1) + timedelta(days=60 * rnd)


@pytest.fixture
def silver(tmp_path):
    keys = {"operation": "Series A", "admin_level": 2}
    rows = [
        keys | {"round": i, "reporting_date": day(i), "admin_code": AREA, "idps": n}
        for i, n in enumerate(FIGURES, 1)
    ]
    # An area that only starts reporting at round 9.
    rows += [
        keys | {"round": i, "reporting_date": day(i), "admin_code": "NG001002", "idps": 900}
        for i in range(9, 13)
    ]
    table = pd.DataFrame(rows)
    folder = tmp_path / "silver"
    folder.mkdir()
    table.assign(reason="Conflict").to_parquet(folder / "idp_reason.parquet")
    table.assign(
        admin_name="x", state_code="NG001", state_name="Northland", assessment_type="SA"
    ).to_parquet(folder / "idp.parquet")
    return folder


@pytest.fixture(scope="session")
def empty_store(tmp_path_factory):
    """Creating MLflow's tables takes seconds, so it is done once and copied."""
    path = tmp_path_factory.mktemp("mlflow") / "mlflow.db"
    mlflow.set_tracking_uri(f"sqlite:///{path.as_posix()}")
    mlflow.search_experiments()
    return path


@pytest.fixture
def store(tmp_path, monkeypatch, empty_store):
    shutil.copy(empty_store, tmp_path)
    monkeypatch.chdir(tmp_path)
    train.connect(tmp_path)
    yield
    mlflow.set_tracking_uri(None)


def metrics(version):
    run = mlflow.MlflowClient().get_model_version(train.MODEL, version).run_id
    return mlflow.get_run(run).data.metrics


def ask(version, rows):
    return mlflow.pyfunc.load_model(f"models:/{train.MODEL}/{version}").predict(rows)


def test_a_version_agrees_with_the_gold_table_on_the_next_round(silver, store, tmp_path):
    """Same limits as stage 3 for the first unseen round: the rule exists in two places."""
    version = train.train(silver, POLICY, MADE_FROM, until=day(8))
    baseline.build(silver, tmp_path / "gold", POLICY, tmp_path / "b.json")
    gold = pd.read_parquet(tmp_path / "gold" / "features.parquet")
    row = gold[(gold["round"] == 9) & (gold["admin_code"] == AREA)]
    answer = ask(version, row[train.INPUTS].astype({"idps": float, "prev_idps": float}))
    assert answer["score"].iloc[0] == pytest.approx(row["score"].iloc[0])
    assert answer["status"].iloc[0] == "alert" and row["alert"].iloc[0]


def test_later_rounds_do_not_change_what_was_learned(silver, store):
    before = train.train(silver, POLICY, MADE_FROM, until=day(8))
    for name in ("idp", "idp_reason"):
        table = pd.read_parquet(silver / f"{name}.parquet")
        table.loc[table["round"] > 8, "idps"] = 7
        table.to_parquet(silver / f"{name}.parquet")
    after = train.train(silver, POLICY, MADE_FROM, until=day(8))
    rows = pd.DataFrame([("Series A", 2, AREA, 15000.0, 10000.0)], columns=train.INPUTS)
    pd.testing.assert_frame_equal(ask(before, rows), ask(after, rows))


def test_frozen_limits_are_compared_with_refreshed_ones(silver, store):
    found = metrics(train.train(silver, POLICY, MADE_FROM, until=day(8)))
    group = "later.series-a.admin2"
    assert found[f"{group}.rounds"] == 4
    assert found[f"{group}.share_not_scored"] == 0.5  # the area that started at round 9
    assert found[f"{group}.alerts_per_round"] == 1
    assert found[f"{group}.alerts_per_round_if_refreshed"] < 1


def test_no_later_rounds_means_no_result_rather_than_zero(silver, store):
    found = metrics(train.train(silver, POLICY, MADE_FROM))
    assert found["areas_learned"] == 1
    assert not [name for name in found if name.startswith("later")]


def test_unknown_or_first_time_areas_are_not_scored(silver, store):
    version = train.train(silver, POLICY, MADE_FROM)
    rows = pd.DataFrame(
        [
            ("Series A", 2, "NG999999", 90000.0, 10.0),
            ("Series A", 2, AREA, 90000.0, None),
            ("Series B", 2, AREA, 90000.0, 10.0),  # same area, other survey series
        ],
        columns=train.INPUTS,
    )
    assert ask(version, rows)["status"].to_list() == ["not scored"] * 3


def test_model_file_holds_no_displacement_figures(silver, store):
    version = train.train(silver, POLICY, MADE_FROM)
    folder = Path(mlflow.artifacts.download_artifacts(f"models:/{train.MODEL}/{version}"))
    stored = list(folder.rglob("*.parquet"))
    assert len(stored) == 1
    assert list(pd.read_parquet(stored[0])) == ["operation", "admin_level", "admin_code", "wobble"]


def test_promote_and_rollback(silver, store):
    with pytest.raises(train.ModelError, match="no model is registered"):
        train.promote()
    first, second, third = (train.train(silver, POLICY, MADE_FROM) for _ in range(3))

    def production():
        return [v["version"] for v in train.versions() if "production" in v["aliases"]]

    assert production() == []  # training alone never changes production
    with pytest.raises(train.ModelError, match="no earlier"):
        train.rollback()
    train.promote(first)
    train.promote(second)
    assert train.promote() == third  # the candidate
    with pytest.raises(train.ModelError, match="already"):
        train.promote(third)
    with pytest.raises(train.ModelError, match="no version 99"):
        train.promote("99")
    assert [str(v) for v in production()] == [third]
    assert (train.rollback(), train.rollback()) == (second, first)
    with pytest.raises(train.ModelError, match="no earlier"):
        train.rollback()
    assert [str(v) for v in production()] == [first]


@pytest.fixture
def remote(tmp_path, empty_store):
    """A second throwaway store standing in for Databricks."""
    folder = tmp_path / "remote"
    folder.mkdir()
    shutil.copy(empty_store, folder)
    uri = f"sqlite:///{(folder / 'mlflow.db').as_posix()}"
    return mlflow.MlflowClient(tracking_uri=uri, registry_uri=uri)


def test_mirror_sends_settings_scores_and_tags_but_no_file(silver, store, remote):
    version = train.train(silver, POLICY, MADE_FROM, until=day(8))
    local_run = mlflow.MlflowClient().get_model_version(train.MODEL, version).run_id
    local = mlflow.get_run(local_run).data
    assert mirror.mirror(remote.tracking_uri, "/Shared/test") == [local_run]

    experiment = remote.get_experiment_by_name("/Shared/test").experiment_id
    [copy] = remote.search_runs([experiment])
    assert copy.data.params == local.params
    assert copy.data.metrics == local.metrics
    assert copy.data.tags["git_commit"] == "abc"
    assert copy.data.tags["model_version"] == version
    assert copy.data.tags[mirror.SOURCE_RUN] == local_run
    assert "mlflow.user" not in copy.data.tags  # names the local Windows user
    assert copy.info.status == "FINISHED"
    # The point of the design: nothing stored, so no model file and no per-area figures.
    assert remote.list_artifacts(copy.info.run_id) == []
    assert list(remote.search_logged_models([experiment])) == []
    assert remote.search_registered_models() == []


def test_mirror_sends_each_run_once(silver, store, remote):
    train.train(silver, POLICY, MADE_FROM)
    assert len(mirror.mirror(remote.tracking_uri, "/Shared/test")) == 1
    assert mirror.mirror(remote.tracking_uri, "/Shared/test") == []
    train.train(silver, POLICY, MADE_FROM)
    assert len(mirror.mirror(remote.tracking_uri, "/Shared/test")) == 1


def test_too_little_history_is_refused(silver, store):
    with pytest.raises(train.ModelError, match="enough history"):
        train.train(silver, POLICY, MADE_FROM, until=day(2))


def test_cli_refuses_to_train_on_uncommitted_code(store, tmp_path, capsys):
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    (tmp_path / "policy.toml").write_text("version = 2")
    assert cli.main(["train"]) == cli.EXIT_INVALID_DATA
    assert "commit these changes first" in capsys.readouterr().err
