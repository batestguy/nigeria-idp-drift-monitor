"""Validation gates: checks across rows that the per-row contract cannot see.

Errors stop the run. Warnings are printed, because they can be genuine field conditions
(for example, areas that were unreachable in a round).
"""

from dataclasses import dataclass
from typing import Literal

import pandas as pd

from dtm_sentinel.rounds import State
from dtm_sentinel.source import AdminLevel

NORTH_EAST = "Lake Chad Basin Crisis"
NORTH_CENTRAL_WEST = "North Central and North West"

# Reviewed quirks in the published history (docs/decision-log.md, 2026-12-19). Listing them
# here lets the backfill pass while the same fault in any other round still stops the run.
KNOWN_MISSING_ROUNDS: dict[str, set[int]] = {NORTH_CENTRAL_WEST: {3}}
KNOWN_STATE_MISMATCH: set[tuple[str, int]] = {(NORTH_EAST, 26)}

COVERAGE_DROP_WARNING = 0.20

ROUND_KEY = ["operation", "roundNumber", "assessmentType"]
BREAKDOWN = ["reportingDate", "displacementReason", "idpOriginAdmin1Pcode"]
AREA_KEY: dict[AdminLevel, list[str]] = {
    0: ["admin0Pcode"],
    1: ["admin1Pcode"],
    2: ["admin1Pcode", "admin2Pcode"],
}


@dataclass(frozen=True)
class Issue:
    severity: Literal["error", "warning"]
    gate: str
    detail: str


def check_duplicates(tables: dict[AdminLevel, pd.DataFrame]) -> list[Issue]:
    issues = []
    for level, df in tables.items():
        count = int(df.duplicated(ROUND_KEY + AREA_KEY[level] + BREAKDOWN).sum())
        if count:
            issues.append(Issue("error", "duplicate-keys", f"admin {level}: {count} repeated rows"))
    return issues


def check_area_codes(admin2: pd.DataFrame) -> list[Issue]:
    """Each local area's code must start with the code of the state it is listed under."""
    bad = admin2[admin2["admin2Pcode"].str[:-3] != admin2["admin1Pcode"]]
    issues = []
    for (op, rnd), group in bad.groupby(["operation", "roundNumber"]):
        known = (op, rnd) in KNOWN_STATE_MISMATCH
        detail = f"{op} round {rnd}: {len(group)} rows list an area under the wrong state"
        issues.append(Issue("warning" if known else "error", "area-codes", detail))
    return issues


def check_rounds(df: pd.DataFrame, known: State) -> list[Issue]:
    """Round numbers have no unexplained gaps, and later rounds have later dates."""
    issues = []
    for key, group in df.groupby("operation"):
        op = str(key)
        mark = known.get(op)
        present = {int(r) for r in group["roundNumber"]}
        start = mark.round + 1 if mark else 1
        gaps = set(range(start, max(present) + 1)) - present
        gaps -= KNOWN_MISSING_ROUNDS.get(op, set())
        if gaps:
            issues.append(Issue("error", "round-gaps", f"{op}: missing rounds {sorted(gaps)}"))

        previous = pd.Timestamp(mark.reporting_date) if mark else None
        spans = group.groupby("roundNumber")["reportingDate"].agg(["min", "max"]).sort_index()
        for rnd, first, last in spans.itertuples():
            if previous is not None and first <= previous:
                detail = f"{op}: round {rnd} is not dated after the round before it"
                issues.append(Issue("error", "round-dates", detail))
            previous = last
    return issues


def check_levels_agree(tables: dict[AdminLevel, pd.DataFrame]) -> list[Issue]:
    """National, state and local totals must match exactly (they do in all history)."""
    totals = pd.DataFrame(
        {lvl: df.groupby(ROUND_KEY)["numPresentIdpInd"].sum() for lvl, df in tables.items()}
    )
    bad = totals[totals.nunique(axis=1, dropna=False) > 1]
    return [
        Issue("error", "levels-agree", f"{op} round {rnd} {kind}: totals by level {row.to_dict()}")
        for (op, rnd, kind), row in bad.iterrows()
    ]


def check_coverage(admin2: pd.DataFrame) -> list[Issue]:
    """Warn when a round covers far fewer local areas than the round before it."""
    issues = []
    areas = admin2.groupby(["operation", "roundNumber"])["admin2Pcode"].nunique()
    for op, series in areas.groupby(level="operation"):
        change = series.droplevel("operation").pct_change()
        for rnd, value in change[change < -COVERAGE_DROP_WARNING].items():
            detail = f"{op} round {rnd}: {-value:.0%} fewer local areas than the round before"
            issues.append(Issue("warning", "coverage", detail))
    return issues


def run_gates(tables: dict[AdminLevel, pd.DataFrame], known: State) -> list[Issue]:
    return [
        *check_duplicates(tables),
        *check_area_codes(tables[2]),
        *check_rounds(tables[2], known),
        *check_levels_agree(tables),
        *check_coverage(tables[2]),
    ]
