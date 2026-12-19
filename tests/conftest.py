"""Synthetic DTM data: the real v3 shape with invented areas and counts."""

import pandas as pd
import pytest

from dtm_sentinel.source import AdminLevel

OP_A, OP_B = "Series A", "Series B"
AREAS = [
    ("Northland", "NGA001", "Alpha", "NGA001001"),
    ("Northland", "NGA001", "Beta", "NGA001002"),
    ("Southland", "NGA002", "Gamma", "NGA002001"),
]


def make_admin2(operation: str = OP_A, rounds: range = range(1, 4)) -> pd.DataFrame:
    rows = []
    for rnd in rounds:
        for i, (a1, p1, a2, p2) in enumerate(AREAS):
            for kind in ("BA", "SA"):
                total = 100 * (i + 1) + rnd
                rows.append(
                    {
                        "id": len(rows) + 1000 * rnd,
                        "operation": operation,
                        "admin0Name": "Nigeria",
                        "admin0Pcode": "NGA",
                        "admin1Name": a1,
                        "admin1Pcode": p1,
                        "admin2Name": a2,
                        "admin2Pcode": p2,
                        "numPresentIdpInd": total,
                        "reportingDate": f"{2020 + rnd}-06-30T00:00:00",
                        "yearReportingDate": 2020 + rnd,
                        "monthReportingDate": 6,
                        "roundNumber": rnd,
                        "displacementReason": "Conflict",
                        "numberMales": float(total // 2) if kind == "SA" else None,
                        "numberFemales": float(total - total // 2) if kind == "SA" else None,
                        "idpOriginAdmin1Name": "Not available",
                        "idpOriginAdmin1Pcode": "Not available",
                        "assessmentType": kind,
                    }
                )
    return pd.DataFrame(rows)


def roll_up(admin2: pd.DataFrame, level: AdminLevel) -> pd.DataFrame:
    """Aggregate the local table to state or national level, as the API does."""
    if level == 2:
        return admin2
    drop = ["id", "admin2Name", "admin2Pcode"] + (
        ["admin1Name", "admin1Pcode"] if not level else []
    )
    sums = ["numPresentIdpInd", "numberMales", "numberFemales"]
    table = admin2.drop(columns=drop)
    keys = [c for c in table.columns if c not in sums]
    out = table.groupby(keys, as_index=False)[sums].sum(min_count=1)
    if level == 1:
        out.insert(0, "id", range(1, len(out) + 1))
    return out


class FakeSource:
    """Stands in for DtMSource: no key, no network."""

    def __init__(self, admin2: pd.DataFrame) -> None:
        self.tables = {0: roll_up(admin2, 0), 1: roll_up(admin2, 1), 2: admin2}
        self.calls: list[tuple[int, str | None, int | None]] = []

    def fetch(
        self, level: AdminLevel, *, operation: str | None = None, from_round: int | None = None
    ) -> pd.DataFrame:
        self.calls.append((level, operation, from_round))
        df = self.tables[level]
        if operation is not None:
            df = df[df["operation"] == operation]
        if from_round is not None:
            df = df[df["roundNumber"] >= from_round]
        return df.reset_index(drop=True)


@pytest.fixture(autouse=True)
def no_live_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make sure no test can use the owner's real key."""
    monkeypatch.delenv("DTMAPI_SUBSCRIPTION_KEY", raising=False)
