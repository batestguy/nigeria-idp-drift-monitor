"""Gold tables, on synthetic silver tables with invented areas and counts."""

import json
import math
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from dtm_sentinel import cli
from dtm_sentinel.baseline import BaselineError, build, choose
from dtm_sentinel.gates import NORTH_CENTRAL_WEST

POLICY = Path(__file__).parents[1] / "policy.toml"
AREA = "NG001001"


@pytest.fixture
def run(tmp_path):
    """Build gold for one local area (and its state) from a list of figures, one per round."""

    def _run(figures, operation="Series A", reasons=None):
        reasons = reasons or ["Conflict"] * len(figures)
        rows = []
        for i, (idps, reason) in enumerate(zip(figures, reasons, strict=True)):
            for level, code in ((1, "NG001"), (2, AREA)):
                rows.append(
                    {
                        "operation": operation,
                        "round": i + 1,
                        "reporting_date": date(2020, 1, 1) + timedelta(days=60 * i),
                        "admin_level": level,
                        "admin_code": code,
                        "admin_name": code,
                        "state_code": "NG001",
                        "state_name": "Northland",
                        "assessment_type": "SA",
                        "idps": idps,
                        "female_share": 0.5,
                        "reason": reason,
                    }
                )
        table = pd.DataFrame(rows)
        silver = tmp_path / "silver"
        silver.mkdir(exist_ok=True)
        table.drop(columns="reason").to_parquet(silver / "idp.parquet")
        keys = ["operation", "round", "reporting_date", "admin_level", "admin_code"]
        table[[*keys, "reason", "idps"]].to_parquet(silver / "idp_reason.parquet")
        report = build(silver, tmp_path / "gold", POLICY, tmp_path / "baseline.json")
        assert json.loads((tmp_path / "baseline.json").read_text()) == report
        features = pd.read_parquet(tmp_path / "gold" / "features.parquet")
        reference = pd.read_parquet(tmp_path / "gold" / "reference.parquet")
        return (
            features[features["admin_code"] == AREA].set_index("round"),
            reference.set_index("admin_code"),
            report,
        )

    return _run


def test_first_figure_is_not_a_change(run):
    features, _, _ = run([1000, 1100, 1000, 1100, 1000, 1100])
    assert pd.isna(features.loc[1, "log_change"])
    assert features.loc[2, "past_changes"] == 0
    # Four equal swings before round 6; a first figure counted as a jump would dwarf them.
    assert features.loc[6, "wobble"] == pytest.approx(math.log(1.1))


def test_area_is_not_scored_until_it_has_enough_history(run):
    features, _, _ = run([1000, 1100, 1000, 1100, 1000, 9000])
    assert features.loc[:5, "alert"].isna().all()
    assert features.loc[6, "alert"]


def test_score_leaves_out_the_round_being_scored(run):
    features, _, _ = run([10000, 11000] * 4 + [20000])
    assert features.loc[9, "wobble"] == pytest.approx(math.log(1.1))
    assert features.loc[9, "score"] == pytest.approx(math.log(20000 / 11000) / math.log(1.1))
    assert features.loc[9, "alert"]


def test_only_the_last_eight_changes_define_normal(run):
    features, reference, _ = run([100, 100000] + [1000] * 9)
    assert features.loc[10, "wobble"] > 1  # the early jumps are still inside the window
    assert reference.loc[AREA, "wobble"] == 0.05  # both have now left it
    assert reference.loc[AREA, ["first_round", "last_round", "last_idps"]].to_list() == [
        3,
        11,
        1000,
    ]


def test_small_numbers_and_small_percentages_do_not_alert(run):
    few, _, _ = run([100] * 6 + [500])
    assert few.loc[7, "score"] > 2.5 and not few.loc[7, "alert"]  # 400 people
    calm, _, _ = run([100000] * 6 + [110000])
    assert calm.loc[7, "change"] == 10000 and not calm.loc[7, "alert"]  # 10% is under 2.5 x 5%


def test_round_9_local_figures_are_skipped_but_not_the_state(run, tmp_path):
    figures = [1000] * 8 + [50000, 1000]
    features, _, _ = run(figures, operation=NORTH_CENTRAL_WEST)
    assert 9 not in features.index
    assert features.loc[10, "prev_round"] == 8 and features.loc[10, "change"] == 0
    table = pd.read_parquet(tmp_path / "gold" / "features.parquet")
    assert 9 in set(table.loc[table["admin_level"] == 1, "round"])


def test_new_wording_is_not_a_new_cause(run):
    reasons = ["Conflict", "Insecurity", "Conflict/violence", "Conflict; natural disaster"]
    features, _, _ = run([1000] * 5, reasons=[*reasons, "Natural disaster"])
    assert features["main_cause"].to_list() == ["Conflict and insecurity"] * 4 + [
        "Natural disaster"
    ]
    assert features.loc[5, "prev_main_cause"] == "Conflict and insecurity"


def test_unknown_cause_stops_the_build(run, tmp_path):
    with pytest.raises(BaselineError, match="unknown cause label.*Famine"):
        run([1000], reasons=["Famine"])
    assert not (tmp_path / "gold").exists()


def test_backtest_prefers_the_trend_only_on_trending_data(run):
    _, _, steady = run([round(10000 * 1.1**i) for i in range(16)])
    assert steady["backtest_winner"] == "trend"
    _, _, swinging = run([10000, 11000] * 8)
    assert swinging["backtest_winner"] == "last_value"


def test_backtest_counts_a_fall_to_zero_as_the_alert_rule_does(run):
    """500 people to 0 is exactly the 500-person limit; 499 to 0 is just under it."""
    for start, alerts in ((500, 1), (499, 0)):
        features, _, report = run([start] * 12 + [0])
        assert bool(features.loc[13, "alert"]) is bool(alerts)
        (row,) = [
            r for r in report["backtest"] if r["method"] == "last_value" and r["admin_level"] == 2
        ]
        assert round(row["alert_rate"] * row["cases"], 2) == alerts


def test_trend_must_win_everywhere():
    def score(level, method, error):
        return {"operation": "A", "admin_level": level, "method": method, "median_error": error}

    split = [score(1, "trend", 1), score(1, "last_value", 2)]
    assert choose(split) == "trend"
    assert choose([*split, score(2, "trend", 2), score(2, "last_value", 1)]) == "last_value"
    assert choose([]) == "last_value"


def test_cli_without_silver_explains_what_to_do(tmp_path, capsys):
    args = ["baseline", "--silver-dir", str(tmp_path), "--out-dir", str(tmp_path / "g")]
    args += ["--policy", str(POLICY), "--report", str(tmp_path / "b.json")]
    assert cli.main(args) == cli.EXIT_INVALID_DATA
    assert "dvc repro" in capsys.readouterr().err
