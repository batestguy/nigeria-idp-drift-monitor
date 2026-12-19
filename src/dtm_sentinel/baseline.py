"""Build the gold tables: features, change scores, the reference and the backtest."""

import json
import tomllib
from datetime import date
from importlib.resources import files
from pathlib import Path
from typing import Any

import duckdb

TABLES = ("features", "reference")
METHOD = "last_value"  # the method gold.sql scores with; the backtest checks it still holds


class BaselineError(ValueError):
    """The gold tables broke one of their own rules; nothing was written."""


def build(silver_dir: Path, gold_dir: Path, policy_path: Path, report_path: Path) -> dict[str, Any]:
    """Write the gold tables and the backtest report. Returns the report."""
    policy = tomllib.loads(policy_path.read_text(encoding="utf-8"))
    with duckdb.connect() as db:
        score(db, silver_dir, policy)
        gold_dir.mkdir(parents=True, exist_ok=True)
        for name in TABLES:
            db.table(name).write_parquet(str(gold_dir / f"{name}.parquet"))
        scores = _rows(db, "FROM backtest")
        # Average number of alerts per round over the last `window` rounds of each series.
        recent = _rows(
            db,
            """
            SELECT operation, admin_level, count(DISTINCT round) AS rounds,
                count(alert) / count(DISTINCT round) AS scored_per_round,
                count_if(alert) / count(DISTINCT round) AS alerts_per_round
            FROM features
            WHERE round IN (
                SELECT DISTINCT f.round FROM features AS f
                WHERE f.operation = features.operation AND f.admin_level = features.admin_level
                ORDER BY f.round DESC LIMIT getvariable('window')
            )
            GROUP BY ALL ORDER BY ALL
            """,
        )

    report = {
        "policy": policy,
        "expected_value_method": METHOD,
        "backtest_winner": choose(scores),
        "backtest": scores,
        "recent_alerts": recent,
    }
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    return report


def score(
    db: duckdb.DuckDBPyConnection,
    silver_dir: Path,
    policy: dict[str, Any],
    until: date | None = None,
) -> None:
    """Create the gold tables in `db`, using only rounds dated up to `until` if it is given."""
    for name in ("idp", "idp_reason"):
        path = silver_dir / f"{name}.parquet"
        if not path.exists():
            raise BaselineError(f"{path} is missing; run `dvc repro` first")
        db.execute(
            f"CREATE TABLE {name} AS SELECT * FROM read_parquet($path) "
            "WHERE $until::DATE IS NULL OR reporting_date <= $until::DATE",
            {"path": str(path), "until": until},
        )
    for key, value in (policy["reference"] | policy["alert"]).items():
        db.execute(f'SET VARIABLE "{key}" = {value!r}')
    db.execute(files("dtm_sentinel").joinpath("gold.sql").read_text(encoding="utf-8"))
    problems = [row[0] for row in db.execute("FROM problems").fetchall()]
    if problems:
        more = f"\n... and {len(problems) - 10} more" if len(problems) > 10 else ""
        raise BaselineError("\n".join(problems[:10]) + more)


def choose(scores: list[dict[str, Any]]) -> str:
    """The trend has to earn its place: it wins only if its median error is lower everywhere."""
    error = {(s["operation"], s["admin_level"], s["method"]): s["median_error"] for s in scores}
    groups = {key[:2] for key in error}
    better = [error[*g, "trend"] < error[*g, "last_value"] for g in groups]
    return "trend" if better and all(better) else "last_value"


def _rows(db: duckdb.DuckDBPyConnection, query: str) -> list[dict[str, Any]]:
    result = db.execute(query)
    names = [column[0] for column in result.description or []]
    return [
        {n: round(v, 4) if isinstance(v, float) else v for n, v in zip(names, row, strict=True)}
        for row in result.fetchall()
    ]
