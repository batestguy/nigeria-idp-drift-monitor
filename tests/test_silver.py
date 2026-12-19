import json
from datetime import UTC, datetime

import pandas as pd
import pytest
from conftest import make_admin2, roll_up

from dtm_sentinel import bronze, cli
from dtm_sentinel.contract import validate
from dtm_sentinel.gates import NORTH_EAST
from dtm_sentinel.silver import SilverError, build

ALPHA, BETA, GAMMA = "NG001001", "NG001002", "NG002001"


@pytest.fixture
def run(tmp_path):
    """Store synthetic rounds, build silver, return (idp, idp_reason, lineage)."""

    def _run(admin2, day=1, **tampered):
        tables = {level: validate(roll_up(admin2, level), level) for level in (0, 1, 2)}
        for level, change in tampered.items():
            change(tables[int(level[-1])])
        bronze.save(tables, tmp_path / "bronze", datetime(2026, 1, day, tzinfo=UTC))
        lineage = build(tmp_path / "bronze", tmp_path / "silver", tmp_path / "lineage.json")
        assert json.loads((tmp_path / "lineage.json").read_text()) == lineage
        read = [
            pd.read_parquet(tmp_path / "silver" / f"{n}.parquet") for n in ("idp", "idp_reason")
        ]
        return *read, lineage

    return _run


def pick(idp, code, rnd=1):
    rows = idp[(idp["admin_code"] == code) & (idp["round"] == rnd)]
    assert len(rows) == 1
    return rows.iloc[0]


def set_kind(raw, kind, amount):
    raw.loc[raw["assessmentType"] == kind, "numPresentIdpInd"] += amount


def test_ba_is_counted_never_the_sum(run):
    raw = make_admin2()
    set_kind(raw, "SA", 1000)
    idp, _, _ = run(raw)
    assert set(idp["assessment_type"]) == {"BA"}
    assert pick(idp, ALPHA)["idps"] == 101
    assert pick(idp, "NG001")["idps"] == 101 + 201
    assert len(idp) == 3 * (3 + 2)  # 3 rounds x (3 local areas + 2 states)


def test_sa_is_counted_when_there_is_no_ba(run):
    raw = make_admin2()
    raw = raw[~((raw["roundNumber"] == 3) & (raw["assessmentType"] == "BA"))]
    idp, _, _ = run(raw)
    assert pick(idp, ALPHA, 2)["assessment_type"] == "BA"
    assert pick(idp, ALPHA, 3)["assessment_type"] == "SA"


def test_north_east_round_21_counts_sa(run):
    raw = make_admin2(NORTH_EAST, range(20, 23))
    set_kind(raw, "SA", 1000)
    idp, _, _ = run(raw)
    assert idp.groupby("round")["assessment_type"].first().to_dict() == {
        20: "BA",
        21: "SA",
        22: "BA",
    }
    assert pick(idp, ALPHA, 21)["idps"] == 1121


def test_date_comes_from_the_counted_measurement(run):
    raw = make_admin2()
    sa = raw["assessmentType"] == "SA"
    raw.loc[sa, "reportingDate"] = raw.loc[sa, "reportingDate"].str.replace("-30", "-11")
    idp, _, _ = run(raw)
    assert str(pick(idp, ALPHA)["reporting_date"])[:10] == "2021-06-30"


def test_sex_share_comes_from_sa(run):
    raw = make_admin2()
    sa = (raw["assessmentType"] == "SA") & (raw["admin2Name"] == "Alpha")
    raw.loc[sa, ["numberMales", "numberFemales"]] = [30.0, 70.0]
    beta = (raw["assessmentType"] == "SA") & (raw["admin2Name"] == "Beta")
    raw.loc[beta, ["numberMales", "numberFemales"]] = [0.0, 0.0]
    idp, _, _ = run(raw)
    assert pick(idp, ALPHA)["female_share"] == pytest.approx(0.7)
    assert pd.isna(pick(idp, BETA)["female_share"])


def test_old_and_new_area_codes_are_one_area(run):
    raw = make_admin2()
    new = raw["roundNumber"] == 3
    for column in ("admin1Pcode", "admin2Pcode"):
        raw.loc[new, column] = raw.loc[new, column].str.replace("NGA", "NG")
    idp, _, _ = run(raw)
    assert idp["admin_code"].nunique() == 5
    assert set(idp["state_code"]) == {"NG001", "NG002"}


def test_wrong_local_area_counts_for_the_state_only(run):
    raw = make_admin2()
    stray = (raw["roundNumber"] == 1) & (raw["admin2Name"] == "Alpha")
    stray &= raw["assessmentType"] == "SA"
    raw.loc[stray, ["admin2Name", "admin2Pcode"]] = ["Gamma", "NGA002001"]
    raw.loc[stray, ["numberMales", "numberFemales"]] = [0.0, 101.0]
    idp, _, _ = run(raw)
    assert pick(idp, GAMMA)["female_share"] == pytest.approx(151 / 301)  # 101 women not added
    assert pd.isna(pick(idp, ALPHA)["female_share"])
    assert pick(idp, "NG001")["female_share"] == pytest.approx((101 + 101) / 302)


def test_reasons_are_split_and_spelling_is_merged(run):
    raw = make_admin2()
    extra = raw[raw["admin2Name"] == "Alpha"].assign(displacementReason="Natural Disaster")
    other = extra.assign(displacementReason="Natural disaster", idpOriginAdmin1Name="Southland")
    raw = pd.concat([raw, extra, other], ignore_index=True)
    idp, reason, _ = run(raw)
    rows = reason[(reason["admin_code"] == ALPHA) & (reason["round"] == 1)]
    assert dict(zip(rows["reason"], rows["idps"], strict=True)) == {
        "Conflict": 101,
        "Natural disaster": 202,
    }
    assert pick(idp, ALPHA)["idps"] == 303


def test_correction_is_used_and_recorded(run):
    raw = make_admin2()
    _, _, first = run(raw)
    assert first["bronze"]["corrected_rounds"] == []
    ba = (raw["roundNumber"] == 2) & (raw["assessmentType"] == "BA")
    raw.loc[ba & (raw["admin2Name"] == "Alpha"), "numPresentIdpInd"] = 5
    idp, _, second = run(raw, day=2)
    assert pick(idp, ALPHA, 2)["idps"] == 5
    assert {(c["round"], c["admin_level"]) for c in second["bronze"]["corrected_rounds"]} == {
        (2, 0),
        (2, 1),
        (2, 2),
    }
    assert first["bronze"]["fingerprint"] != second["bronze"]["fingerprint"]
    assert first["bronze"]["files_used"] == second["bronze"]["files_used"] == 9


def test_same_data_gives_the_same_files(run, tmp_path):
    run(make_admin2())
    before = {p.name: p.read_bytes() for p in (tmp_path / "silver").iterdir()}
    run(make_admin2(), day=2)
    assert {p.name: p.read_bytes() for p in (tmp_path / "silver").iterdir()} == before


def test_total_that_differs_from_national_stops_the_build(run, tmp_path):
    def lose_people(table):
        table.loc[0, "numPresentIdpInd"] -= 1

    with pytest.raises(SilverError, match="admin 2: total differs"):
        run(make_admin2(), level_2=lose_people)
    assert not (tmp_path / "silver").exists()
    assert not (tmp_path / "lineage.json").exists()


def test_cli_without_data_explains_what_to_do(tmp_path, capsys):
    args = ["silver", "--data-dir", str(tmp_path), "--out-dir", str(tmp_path / "s")]
    assert cli.main([*args, "--lineage", str(tmp_path / "l.json")]) == cli.EXIT_INVALID_DATA
    assert "dtm-sentinel ingest" in capsys.readouterr().err
