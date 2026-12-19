import pytest
from conftest import make_admin2, roll_up

from dtm_sentinel.contract import ContractError, validate


@pytest.mark.parametrize("level", [0, 1, 2])
def test_good_rows_pass_and_get_types(level):
    raw = roll_up(make_admin2(), level)
    out = validate(raw, level)
    assert len(out) == len(raw)
    assert out["reportingDate"].dt.year.min() == 2021
    assert out["numberMales"].dtype == "Int64"
    assert out.loc[out["assessmentType"] == "BA", "numberMales"].isna().all()


def test_2026_style_codes_pass():
    raw = make_admin2()
    for col in ("admin1Pcode", "admin2Pcode"):
        raw[col] = raw[col].str.replace("NGA", "NG")
    validate(raw, 2)


def test_missing_and_unknown_columns_are_named():
    raw = make_admin2().rename(columns={"numPresentIdpInd": "idps"})
    with pytest.raises(ContractError, match=r"numPresentIdpInd.*idps"):
        validate(raw, 2)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("admin2Pcode", None),
        ("admin2Pcode", "Not available"),
        ("numPresentIdpInd", -1),
        ("numPresentIdpInd", "many"),
        ("numPresentIdpInd", None),
        ("assessmentType", "XX"),
        ("roundNumber", 0),
        ("monthReportingDate", 7),
    ],
)
def test_bad_values_are_rejected(column, value):
    raw = make_admin2().astype(object)
    raw.loc[0, column] = value
    with pytest.raises(ContractError, match="1 invalid value"):
        validate(raw, 2)
