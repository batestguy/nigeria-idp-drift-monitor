from datetime import date

import pandas as pd
import pytest
from conftest import OP_A, make_admin2, roll_up

from dtm_sentinel import gates
from dtm_sentinel.contract import validate
from dtm_sentinel.rounds import RoundMark


def tables_from(admin2):
    return {level: validate(roll_up(admin2, level), level) for level in (0, 1, 2)}


def found(tables, known=None):
    return {(i.severity, i.gate) for i in gates.run_gates(tables, known or {})}


def test_clean_data_raises_nothing():
    assert found(tables_from(make_admin2())) == set()


def test_duplicate_key():
    tables = tables_from(make_admin2())
    tables[2] = pd.concat([tables[2], tables[2].head(1)], ignore_index=True)
    assert ("error", "duplicate-keys") in found(tables)


def test_levels_disagree():
    tables = tables_from(make_admin2())
    tables[1].loc[0, "numPresentIdpInd"] += 1
    assert found(tables) == {("error", "levels-agree")}


def test_round_missing_from_one_level():
    tables = tables_from(make_admin2())
    tables[1] = tables[1][tables[1]["roundNumber"] != 2]
    assert found(tables) == {("error", "levels-agree")}


def test_round_gap_and_known_gap(monkeypatch):
    raw = make_admin2()
    tables = tables_from(raw[raw["roundNumber"] != 2])
    assert found(tables) == {("error", "round-gaps")}
    monkeypatch.setattr(gates, "KNOWN_MISSING_ROUNDS", {OP_A: {2}})
    assert found(tables) == set()


def test_gap_since_last_ingested_round():
    known = {OP_A: RoundMark(round=3, reporting_date=date(2023, 6, 30))}
    assert found(tables_from(make_admin2(rounds=range(4, 5))), known) == set()
    assert found(tables_from(make_admin2(rounds=range(5, 6))), known) == {("error", "round-gaps")}


def test_dates_must_move_forward():
    tables = tables_from(make_admin2())
    for df in tables.values():
        df.loc[df["roundNumber"] == 3, "reportingDate"] = pd.Timestamp("2021-01-31")
    assert found(tables) == {("error", "round-dates")}
    known = {OP_A: RoundMark(round=3, reporting_date=date(2030, 1, 1))}
    new = tables_from(make_admin2(rounds=range(4, 5)))
    assert found(new, known) == {("error", "round-dates")}


@pytest.mark.parametrize("known", [False, True])
def test_area_under_wrong_state(known, monkeypatch):
    raw = make_admin2()
    raw.loc[0, ["admin1Name", "admin1Pcode"]] = ["Southland", "NGA002"]
    if known:
        monkeypatch.setattr(gates, "KNOWN_STATE_MISMATCH", {(OP_A, 1)})
    assert found(tables_from(raw)) == {("warning" if known else "error", "area-codes")}


def test_coverage_drop_only_warns():
    raw = make_admin2()
    raw = raw[~((raw["roundNumber"] == 3) & (raw["admin2Name"] == "Gamma"))]
    assert found(tables_from(raw)) == {("warning", "coverage")}
