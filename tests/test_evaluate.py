"""Evaluation tools, on synthetic gold tables with invented areas and counts."""

import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from dtm_sentinel import audit, baseline, cli, drift, evaluate
from dtm_sentinel.change_score import ChangeScore

POLICY = Path(__file__).parents[1] / "policy.toml"
OP = "Series A"


@pytest.fixture(scope="module")
def gold(tmp_path_factory):
    """Forty areas over twelve rounds. Area 0 jumps in round 12; one joins late; one falls to 0."""
    root = tmp_path_factory.mktemp("evaluate")
    rows = []
    for area in range(40):
        for rnd in range(1, 13):
            if area == 1 and rnd < 10:
                continue  # too little history to be scored
            if area == 2 and rnd == 11:
                continue  # skipped a round
            idps = 1000 * (area + 1) + 60 * ((rnd * (area + 3)) % 5)
            if area == 0 and rnd == 12:
                idps = 9000
            if area == 3 and rnd == 12:
                idps = 0
            rows.append(
                {
                    "operation": OP,
                    "admin_level": 2,
                    "round": rnd,
                    "reporting_date": date(2024, 1, 1) + timedelta(days=60 * rnd),
                    "admin_code": f"NG001{area:03d}",
                    "idps": idps,
                    "admin_name": f"Area {area}",
                    "state_code": "NG001",
                    "state_name": "Northland",
                    "assessment_type": "SA",
                    "reason": "Conflict",
                }
            )
    table = pd.DataFrame(rows)
    (root / "silver").mkdir()
    table.drop(columns="reason").to_parquet(root / "silver" / "idp.parquet")
    table.to_parquet(root / "silver" / "idp_reason.parquet")
    baseline.build(root / "silver", root / "gold", POLICY, root / "b.json")

    features = pd.read_parquet(root / "gold" / "features.parquet")
    model = ChangeScore()
    model.wobbles = features.loc[features["round"] == 12, [*evaluate.KEYS, "wobble"]].dropna()
    model.limits = {"wobbles": 2.5, "min_people": 500}

    class Stored:
        def predict(self, rows):
            return model.predict(None, rows)

    drift.check(root / "gold", Stored(), "1", "2025-11-30", root / "reports", root / "log")
    return root


def test_the_stored_model_and_the_table_apply_the_same_rule(gold):
    """Covers a fall to zero, a skipped round and an area with too little history."""
    found = evaluate.consistency(gold / "silver", gold / "gold", POLICY)
    assert found["different_answers"] == 0
    assert found["rows_compared"] > 200 and found["not_scored"] > 0


def test_consistency_notices_a_different_rule(gold, tmp_path):
    other = tmp_path / "policy.toml"
    other.write_text(POLICY.read_text("utf-8").replace("min_people = 500", "min_people = 50000"))
    assert evaluate.consistency(gold / "silver", gold / "gold", other)["different_answers"] > 0


def test_both_rules_get_the_same_number_of_flags(gold):
    (row,) = evaluate.compare(gold / "gold")
    assert row["flags_each"] == 2 and row["flagged_by_both"] == 2  # the jump and the fall to 0
    assert row["ours"]["next_round_known"] == 0 and row["ours"]["interval_95"] == [0.0, 1.0]


def test_wilson_interval_is_honest_about_small_counts():
    assert evaluate.wilson(0, 0) == (0.0, 1.0)
    low, high = evaluate.wilson(7, 13)  # textbook value
    assert low == pytest.approx(0.2914, abs=1e-3) and high == pytest.approx(0.7679, abs=1e-3)
    assert evaluate.wilson(0, 10)[1] > 0.25


def judge(folder: Path, flagged: str, others: str, evidence: str = "https://example.org") -> None:
    key = pd.read_csv(folder / "key.csv")
    sheet = pd.read_csv(folder / "cases.csv", dtype=str, keep_default_na=False)
    sheet["verdict"] = [flagged if hit else others for hit in key["flagged"]]
    sheet["evidence"], sheet["minutes"] = evidence, "4"
    sheet.to_csv(folder / "cases.csv", index=False)


def test_worksheet_is_repeatable_blind_and_weighted(gold, tmp_path):
    first = evaluate.worksheet(gold / "gold", gold / "reports", tmp_path / "a", seed=7)
    evaluate.worksheet(gold / "gold", gold / "reports", tmp_path / "b", seed=7)
    evaluate.worksheet(gold / "gold", gold / "reports", tmp_path / "c", seed=8)
    sheet = (tmp_path / "a" / "cases.csv").read_text("utf-8")
    assert sheet == (tmp_path / "b" / "cases.csv").read_text("utf-8")
    assert sheet != (tmp_path / "c" / "cases.csv").read_text("utf-8")
    header = sheet.splitlines()[0]
    assert "flagged" not in header and "score" not in header and "stratum" not in header
    key = pd.read_csv(tmp_path / "a" / "key.csv")
    assert first["flagged"] == 2 == key["flagged"].sum()
    assert key["weight"].sum() == pytest.approx(39)  # every scored area is represented exactly once
    with pytest.raises(evaluate.EvaluationError, match="already holds"):
        evaluate.worksheet(gold / "gold", gold / "reports", tmp_path / "a", seed=7)


def test_rounds_seen_before_the_protocol_stay_out(gold, tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate, "PILOT", {(OP, 12)})
    with pytest.raises(evaluate.EvaluationError, match="no series"):
        evaluate.worksheet(gold / "gold", gold / "reports", tmp_path / "a", seed=7)
    args = (gold / "gold", gold / "reports", tmp_path / "a", 7)
    assert evaluate.worksheet(*args, pilot=True)["flagged"] == 2


def test_summary_keeps_unknown_and_zero_apart(gold, tmp_path):
    folder = tmp_path / "a"
    evaluate.worksheet(gold / "gold", gold / "reports", folder, seed=7)
    empty = evaluate.summarise(folder)
    assert empty["share_of_flags_real"] is None and empty["estimated_missed_areas"] is None
    assert empty["not_yet_judged"] == empty["cases"]

    judge(folder, "real", "not real")
    done = evaluate.summarise(folder)
    assert done["share_of_flags_real"] == 1.0 and done["share_interval_95"][0] < 0.5
    assert done["estimated_missed_areas"] == 0 and done["missed_range"][1] > 5
    assert "Area" not in json.dumps(done) and "NG001" not in json.dumps(done)

    judge(folder, "inconclusive", "real")
    unsure = evaluate.summarise(folder)
    assert unsure["flags_settled"] == 0 and unsure["share_of_flags_real"] is None
    sampled = sum(s["real"] for s in unsure["unflagged_strata"])
    assert unsure["missed_range"][0] >= sampled and unsure["missed_range"][1] == 37
    assert unsure["estimated_missed_areas"] == 37  # all unflagged scored areas, weighted up


def test_a_verdict_without_evidence_or_with_a_typo_is_refused(gold, tmp_path):
    folder = tmp_path / "a"
    evaluate.worksheet(gold / "gold", gold / "reports", folder, seed=7)
    judge(folder, "real", "not real", evidence=" ")
    with pytest.raises(evaluate.EvaluationError, match="needs evidence"):
        evaluate.summarise(folder)
    judge(folder, "maybe", "real")
    with pytest.raises(evaluate.EvaluationError, match="unknown verdict"):
        evaluate.summarise(folder)


def test_cli_writes_the_comparison_and_asks_for_a_seed(gold, tmp_path, capsys):
    out = tmp_path / "comparison.json"
    args = ["evaluate", "compare", "--silver-dir", str(gold / "silver")]
    args += ["--gold-dir", str(gold / "gold"), "--policy", str(POLICY), "--out", str(out)]
    assert cli.main(args) == 0
    assert json.loads(out.read_text())["rule_consistency"]["different_answers"] == 0
    assert cli.main(["evaluate", "worksheet", "--folder", str(tmp_path)]) == 1
    assert "--seed" in capsys.readouterr().err
    assert audit.PRIVATE.exists() is False
