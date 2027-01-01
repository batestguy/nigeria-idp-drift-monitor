"""Tools to find out whether the alerts are useful (docs/evaluation-protocol.md).

Three separate questions, three functions:
- `consistency`: do the stage 3 table and the stored model apply the same rule?
- `compare`: with the same number of reviews per round, how do our flags differ from simply
  picking the biggest changes? Uses past rounds only and cannot say which flags are right.
- `worksheet` and `summarise`: a blind check by people. The worksheet mixes every flag with a
  random sample of areas that were not flagged and hides which is which.

Worksheets hold unpublished figures, so they go to the git-ignored `private/` folder.
"""

import json
import math
import tomllib
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from dtm_sentinel import baseline

Z = 1.96  # 95% intervals
KEYS = ["operation", "admin_level", "admin_code"]
VERDICTS = ("real", "not real", "inconclusive")
NEAR = 1.0  # unflagged areas beyond one usual wobble are sampled separately: misses live there


# Flagged before the protocol was written: a pilot, never part of the evaluation itself.
PILOT = {("Lake Chad Basin Crisis", 52), ("North Central and North West", 19)}


class EvaluationError(ValueError):
    """The worksheet or the tables cannot be used as they are."""


def wilson(hits: int, cases: int) -> tuple[float, float]:
    """95% interval for a share. Stays sensible for small counts and for 0 or all hits."""
    if cases == 0:
        return 0.0, 1.0
    share, base = hits / cases, 1 + Z**2 / cases
    centre = (share + Z**2 / (2 * cases)) / base
    half = Z * math.sqrt(share * (1 - share) / cases + Z**2 / (4 * cases**2)) / base
    return max(0.0, centre - half), min(1.0, centre + half)


def consistency(
    silver_dir: Path, gold_dir: Path, policy_path: Path, rounds: int = 8
) -> dict[str, int]:
    """Freeze a model just before each recent round and compare its answers with the gold table."""
    from dtm_sentinel.change_score import ChangeScore

    policy = tomllib.loads(policy_path.read_text(encoding="utf-8"))
    features = pd.read_parquet(gold_dir / "features.parquet")
    compared = different = not_scored = 0
    for _, series in features.groupby("operation"):
        for rnd in sorted(series["round"].unique())[-rounds:]:
            rows = series[(series["round"] == rnd) & series["prev_idps"].notna()]
            until = series.loc[series["round"] < rnd, "reporting_date"].max()
            with duckdb.connect() as db:
                baseline.score(db, silver_dir, policy, until)
                learned = db.execute(
                    f"SELECT {', '.join(KEYS)}, wobble FROM reference WHERE wobble IS NOT NULL"
                ).df()
            model = ChangeScore()
            model.wobbles, model.limits = learned, policy["alert"]
            status = model.predict(None, rows)["status"]
            gold = rows["alert"].map({True: "alert", False: "normal"}).fillna("not scored")
            compared += len(rows)
            not_scored += int((status == "not scored").sum())
            different += int((status != gold).sum())
    return {"rows_compared": compared, "not_scored": not_scored, "different_answers": different}


def compare(gold_dir: Path, rounds: int = 8) -> list[dict[str, Any]]:
    """Our rule against "biggest change first" with the same number of flags in every round."""
    features = pd.read_parquet(gold_dir / "features.parquet")
    features = features[features["admin_level"] == 2].sort_values([*KEYS, "round"])
    after = features.groupby(KEYS)[["round", "idps"]].shift(-1)
    results = []
    for operation, series in features.groupby("operation"):
        series = series.copy()
        # Only the very next round counts; an area missing from it is "not known".
        order = sorted(series["round"].unique())
        following = series["round"].map(dict(zip(order, order[1:], strict=False)))
        series["next_idps"] = after["idps"].where(after["round"] == following)
        recent = sorted(series["round"].unique())[-rounds:]
        scored = series[series["round"].isin(recent) & series["alert"].notna()].copy()
        scored["ours"] = scored["alert"].astype(bool)
        workload = scored.groupby("round")["ours"].transform("sum")
        size = scored["change"].abs()
        scored["simple"] = size.groupby(scored["round"]).rank("first", ascending=False) <= workload
        # Held: by the next round at least half of the change was still there.
        kept = (scored["next_idps"] - scored["prev_idps"]) / scored["change"].where(size > 0)
        scored["held"] = (kept >= 0.5).where(scored["next_idps"].notna() & (size > 0))
        big = scored["prev_idps"] >= scored.groupby("round")["prev_idps"].transform("median")
        row: dict[str, Any] = {
            "series": operation,
            "rounds": [int(r) for r in recent],
            "scored": len(scored),
            "flags_each": int(scored["ours"].sum()),
            "flagged_by_both": int((scored["ours"] & scored["simple"]).sum()),
        }
        for name in ("ours", "simple"):
            picked = scored[scored[name]]
            known = picked["held"].dropna().astype(bool)
            low, high = wilson(int(known.sum()), len(known))
            row[name] = {
                "share_in_larger_half_of_areas": _round(big[picked.index].mean()),
                "median_change_percent": _round(
                    100 * (picked["change"].abs() / picked["prev_idps"]).median(), 1
                ),
                "next_round_known": len(known),
                "change_held": int(known.sum()),
                "share_held": _round(known.mean()),
                "interval_95": [_round(low), _round(high)],
            }
        results.append(row)
    return results


def worksheet(
    gold_dir: Path,
    reports_dir: Path,
    out_dir: Path,
    seed: int,
    per_stratum: int = 10,
    *,
    pilot: bool = False,
) -> dict[str, int]:
    """Write `cases.csv` for reviewers and `key.csv`, which says which cases were flagged.

    Local areas only: a state's total contains its local areas, so the two are not separate cases.
    """
    if any((out_dir / name).exists() for name in ("cases.csv", "key.csv")):
        raise EvaluationError(f"{out_dir} already holds a worksheet; choose another folder")
    features = pd.read_parquet(gold_dir / "features.parquet")
    flagged: dict[tuple[str, int], set[tuple[int, str]]] = {}
    for path in reports_dir.glob("*/round-*.json"):
        report = json.loads(path.read_text(encoding="utf-8"))
        flagged[report["operation"], report["round"]] = {
            (f["admin_level"], f["admin_code"]) for f in report["flagged"]
        }
    rng = np.random.default_rng(seed)
    picked = []
    for operation, series in features.groupby("operation", sort=True):
        rnd = int(series["round"].max())
        if ((operation, rnd) in PILOT) != pilot:
            continue
        if (operation, rnd) not in flagged:
            raise EvaluationError(f"{operation} round {rnd} has no report; run `drift` first")
        local = (series["round"] == rnd) & (series["admin_level"] == 2)
        rows = series[local & series["score"].notna()].copy()
        hits = flagged[str(operation), rnd]
        rows["flagged"] = [
            (level, code) in hits
            for level, code in zip(rows["admin_level"], rows["admin_code"], strict=True)
        ]
        near = rows["score"].abs() >= NEAR
        rows["stratum"] = np.where(rows["flagged"], "flagged", np.where(near, "near", "calm"))
        for stratum, group in rows.groupby("stratum", sort=True):
            group = group.sort_values(["admin_level", "admin_code"])
            take = len(group) if stratum == "flagged" else min(per_stratum, len(group))
            chosen = group.iloc[rng.permutation(len(group))[:take]]
            picked.append(chosen.assign(stratum_size=len(group), weight=len(group) / take))
    if not picked:
        raise EvaluationError("no series has a round for this worksheet; see PILOT in evaluate.py")
    cases = pd.concat(picked, ignore_index=True)
    cases = cases.iloc[rng.permutation(len(cases))].reset_index(drop=True)
    cases.insert(0, "case", [f"C{i:03d}" for i in range(1, len(cases) + 1)])
    shown = ["case", "operation", "round", "reporting_date", "admin_name", "state_name"]
    shown += ["prev_round", "prev_idps", "idps", "change"]
    sheet = cases[shown].copy()
    for blank in ("verdict", "evidence", "minutes"):
        sheet[blank] = ""
    out_dir.mkdir(parents=True, exist_ok=True)
    sheet.to_csv(out_dir / "cases.csv", index=False)
    hidden = ["case", *KEYS, "round", "flagged", "stratum", "stratum_size", "weight", "score"]
    cases[hidden].to_csv(out_dir / "key.csv", index=False)
    return {"cases": len(cases), "flagged": int(cases["flagged"].sum())}


def summarise(folder: Path) -> dict[str, Any]:
    """Useful flags and estimated misses from a completed worksheet. Counts only, no areas."""
    cases = pd.read_csv(folder / "cases.csv", dtype=str, keep_default_na=False)
    key = pd.read_csv(folder / "key.csv")
    table = key.merge(cases[["case", "verdict", "evidence", "minutes"]], on="case", validate="1:1")
    if len(table) != len(key) or len(cases) != len(key):
        raise EvaluationError("the worksheet and its key do not hold the same cases")
    table["verdict"] = table["verdict"].str.strip().str.lower()
    unknown = sorted(set(table["verdict"]) - {*VERDICTS, ""})
    if unknown:
        raise EvaluationError(f"unknown verdict(s) {unknown}; use one of {VERDICTS}")
    settled = table["verdict"].isin(["real", "not real"])
    bare = table.loc[settled & (table["evidence"].str.strip() == ""), "case"].tolist()
    if bare:
        raise EvaluationError(f"a verdict needs evidence; missing for {', '.join(bare)}")

    flags = table[table["flagged"]]
    useful = flags[flags["verdict"].isin(["real", "not real"])]
    hits = int((useful["verdict"] == "real").sum())
    missed = low = high = 0.0
    strata = []
    for (operation, stratum), group in table[~table["flagged"]].groupby(["operation", "stratum"]):
        known = group[group["verdict"].isin(["real", "not real"])]
        found, size = int((known["verdict"] == "real").sum()), int(group["stratum_size"].iloc[0])
        below, above = wilson(found, len(known))
        # With nothing settled in a stratum its misses are unknown, not zero: the interval is
        # the whole stratum and the point estimate is withheld.
        missed += size * found / len(known) if len(known) else math.nan
        # What was seen for certain limits the range on both sides.
        low += max(found, size * below)
        high += min(size - (len(known) - found), size * above)
        strata.append(
            {
                "series": operation,
                "stratum": stratum,
                "areas": size,
                "sampled": len(group),
                "settled": len(known),
                "real": found,
            }
        )
    minutes = pd.to_numeric(table["minutes"], errors="coerce").dropna()
    done = bool(len(useful))
    return {
        "cases": len(table),
        "not_yet_judged": int((table["verdict"] == "").sum()),
        "inconclusive": int((table["verdict"] == "inconclusive").sum()),
        "flags_settled": len(useful),
        "flags_real": hits,
        "share_of_flags_real": _round(hits / len(useful)) if done else None,
        "share_interval_95": [_round(x) for x in wilson(hits, len(useful))] if done else None,
        "estimated_missed_areas": None if math.isnan(missed) else _round(missed, 1),
        "missed_range": [_round(low, 1), _round(high, 1)],
        "unflagged_strata": strata,
        "median_minutes_per_case": _round(minutes.median(), 1) if len(minutes) else None,
    }


def _round(value: Any, digits: int = 3) -> float | None:
    return None if pd.isna(value) else round(float(value), digits)
