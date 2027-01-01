"""Check each survey series' newest round with the production model and open flags for review.

The model version that carries the `production` alias decides what is flagged (decision
2026-12-20), so `promote` and `rollback` change the outcome. The gold `alert` column, whose limits
are updated every round from the rounds before the one judged ("on-the-day limits"), is shown
beside it for comparison only. A version that already learned from the round judged has seen the
answer: its report is written, but no flag is opened, because an opened flag is never withdrawn.
Areas that stop reporting and changes of main cause are listed but never flagged.
"""

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from dtm_sentinel import audit, bronze

INPUTS = ["operation", "admin_level", "admin_code", "idps", "prev_idps"]  # as train.INPUTS
LEVELS = {1: "state", 2: "local area"}
CREDIT = (
    "Source: International Organization for Migration (IOM), {month}, Displacement Tracking "
    "Matrix (DTM), <https://dtm.iom.int>. Data accessed through the DTM API."
)


class DriftError(ValueError):
    """The check could not run; no report was written and no flag was opened."""


@dataclass
class RoundReport:
    operation: str
    round: int
    reporting_date: str
    model_version: str
    model_data_until: str
    checked_at: str
    areas: dict[str, int]
    flagged: list[dict[str, Any]]
    went_quiet: list[dict[str, Any]]
    cause_changed: list[dict[str, Any]]
    day_limits_only: list[dict[str, Any]]
    saw_round: bool
    warnings: list[str] = field(default_factory=list)
    opened: list[str] = field(default_factory=list)
    still_pending: list[str] = field(default_factory=list)
    made_with: dict[str, Any] = field(default_factory=dict)


def alert_id(operation: str, rnd: int, level: int, code: str) -> str:
    return f"{bronze.slug(operation)}/r{rnd}/a{level}/{code}"


def check(
    gold_dir: Path,
    model: Any,
    version: str,
    data_until: str,
    reports_dir: Path = Path("reports"),
    log: Path = audit.LOG,
    made_with: dict[str, Any] | None = None,
) -> list[RoundReport]:
    """Score the newest round of every series, write its report and open new flags."""
    features, reference = _read(gold_dir, "features"), _read(gold_dir, "reference")
    known = audit.states(audit.read(log))
    reports = []
    for operation, rows in features.groupby("operation", sort=True):
        report = _check_round(str(operation), rows, reference, model, version, data_until)
        report.warnings += _skipped(report, rows, reports_dir)
        report.made_with = made_with or {}
        for row in report.flagged:
            if row["alert_id"] not in known and not report.saw_round:
                audit.append(_opening(report, row), log)
                report.opened.append(row["alert_id"])
        for row in report.flagged:
            row["review"] = known.get(
                row["alert_id"], "not opened" if report.saw_round else audit.PENDING
            )
        prefix = f"{bronze.slug(report.operation)}/r{report.round}/"
        flagged = {row["alert_id"] for row in report.flagged}
        report.still_pending = [
            key
            for key, state in known.items()
            if key.startswith(prefix) and state == audit.PENDING and key not in flagged
        ]
        _write(report, reports_dir)
        reports.append(report)
    return reports


def _check_round(
    operation: str,
    rows: pd.DataFrame,
    reference: pd.DataFrame,
    model: Any,
    version: str,
    data_until: str,
) -> RoundReport:
    latest = int(rows["round"].max())
    new = rows[rows["round"] == latest].reset_index(drop=True)
    day = pd.Timestamp(new["reporting_date"].max()).date()
    warnings = []
    try:
        learned_to: date | None = date.fromisoformat(data_until)
    except ValueError:
        learned_to = None
        warnings.append(f"Model version {version} does not record which data it learned from.")
    saw_round = learned_to is not None and learned_to >= day
    if saw_round:
        warnings.append(
            f"Model version {version} learned from data up to {data_until}, which includes "
            "this round: its limits already contain these changes, so it flags less than it "
            "would have on the day. No flag was opened for review. Promote a version trained "
            "on earlier data (`train --until`) and run the check again."
        )
    for level, at_level in rows.groupby("admin_level"):
        if at_level["round"].max() < latest:
            warnings.append(
                f"No {LEVELS.get(int(level), f'admin {level}')} figures are usable for round "
                f"{latest} (latest usable: round {at_level['round'].max()}), so that level "
                "was not checked."
            )
    compared = new[new["prev_idps"].notna()].reset_index(drop=True)
    answers = (
        model.predict(compared[INPUTS].astype({"idps": float, "prev_idps": float}))
        if len(compared)
        else pd.DataFrame({"score": [], "status": []})
    )
    compared = compared.assign(model_score=answers["score"], status=answers["status"])
    hit = compared[compared["status"] == "alert"].sort_values(
        "model_score", key=abs, ascending=False
    )
    day_only = compared[(compared["alert"] == True) & (compared["status"] != "alert")]  # noqa: E712
    return RoundReport(
        operation=operation,
        round=latest,
        reporting_date=str(day),
        model_version=version,
        model_data_until=data_until,
        checked_at=audit.now(),
        areas={
            "reported": len(new),
            "first_time": int(new["prev_idps"].isna().sum()),
            "scored": int((compared["status"] != "not scored").sum()),
            "not_scored": int((compared["status"] == "not scored").sum()),
            "flagged": len(hit),
        },
        flagged=[_flag(operation, latest, row) for row in hit.to_dict("records")],
        went_quiet=_quiet(operation, rows, reference),
        cause_changed=[
            _area(row) | {"from": row["prev_main_cause"], "to": row["main_cause"]}
            for row in new.to_dict("records")
            if pd.notna(row["prev_main_cause"])
            and pd.notna(row["main_cause"])
            and row["main_cause"] != row["prev_main_cause"]
        ],
        day_limits_only=[
            _area(r)
            | {
                "alert_id": alert_id(operation, latest, int(r["admin_level"]), r["admin_code"]),
                "score": round(float(r["score"]), 2),
            }
            for r in day_only.to_dict("records")
        ],
        saw_round=saw_round,
        warnings=warnings,
    )


def _quiet(operation: str, rows: pd.DataFrame, reference: pd.DataFrame) -> list[dict[str, Any]]:
    """Areas that reported in the series' previous round at their level but not in the newest."""
    quiet = []
    for level, at_level in rows.groupby("admin_level"):
        rounds = sorted(at_level["round"].unique())
        if len(rounds) < 2 or rounds[-1] != rows["round"].max():
            continue
        before = reference[
            (reference["operation"] == operation)
            & (reference["admin_level"] == level)
            & (reference["last_round"] == rounds[-2])
        ]
        quiet += [
            _area(row) | {"last_round": int(row["last_round"]), "last_idps": int(row["last_idps"])}
            for row in before.to_dict("records")
        ]
    return quiet


def _skipped(report: RoundReport, rows: pd.DataFrame, reports_dir: Path) -> list[str]:
    """Rounds between the last one reported and this one: they are never checked afterwards."""
    folder = reports_dir / bronze.slug(report.operation)
    done = [int(p.stem.split("-")[1]) for p in folder.glob("round-*.json")]
    before = [r for r in done if r < report.round]
    if not before:
        return []
    missed = sorted(r for r in rows["round"].unique() if max(before) < r < report.round)
    if not missed:
        return []
    return [
        f"Round(s) {', '.join(map(str, missed))} arrived since the last report and were not "
        "checked: only the newest round is checked, and this round is compared with the one "
        "just before it."
    ]


def _area(row: dict[str, Any]) -> dict[str, Any]:
    level = int(row["admin_level"])
    return {
        "admin_level": level,
        "admin_code": row["admin_code"],
        "area": row["admin_name"] if level == 1 else f"{row['admin_name']} ({row['state_name']})",
    }


def _flag(operation: str, rnd: int, row: dict[str, Any]) -> dict[str, Any]:
    return _area(row) | {
        "alert_id": alert_id(operation, rnd, int(row["admin_level"]), row["admin_code"]),
        "prev_round": int(row["prev_round"]),
        "prev_idps": int(row["prev_idps"]),
        "idps": int(row["idps"]),
        "change": int(row["change"]),
        "percent_change": round(100 * (row["idps"] / row["prev_idps"] - 1), 1)
        if row["prev_idps"]
        else None,
        "score": round(float(row["model_score"]), 2),
        "day_limits_agree": bool(row["alert"]) if pd.notna(row["alert"]) else None,
        "main_cause": row["main_cause"],
    }


def _opening(report: RoundReport, row: dict[str, Any]) -> dict[str, Any]:
    keep = ("area", "prev_round", "prev_idps", "idps", "change", "score")
    return {
        "event": "opened",
        "alert_id": row["alert_id"],
        "status": audit.PENDING,
        "at": report.checked_at,
        "by": "dtm-sentinel",
        "model_version": report.model_version,
        "reporting_date": report.reporting_date,
    } | {key: row[key] for key in keep}


def _read(gold_dir: Path, name: str) -> pd.DataFrame:
    path = gold_dir / f"{name}.parquet"
    if not path.exists():
        raise DriftError(f"{path} is missing; run `dvc repro` first")
    return pd.read_parquet(path)


def _write(report: RoundReport, reports_dir: Path) -> None:
    folder = reports_dir / bronze.slug(report.operation)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"round-{report.round:03d}"
    (folder / f"{name}.json").write_text(
        json.dumps(asdict(report), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (folder / f"{name}.md").write_text(render(report), encoding="utf-8", newline="\n")


def render(r: RoundReport) -> str:
    """A plain-language page; GitHub shows Markdown as a formatted page."""
    a = r.areas
    month = pd.Timestamp(r.checked_at).strftime("%B %Y")
    lines = [
        f"# {r.operation}: round {r.round} ({r.reporting_date})",
        "",
        f"Checked {r.checked_at} with model version {r.model_version} "
        f"(learned from data up to {r.model_data_until}).",
        "",
        f"{a['reported']} areas reported. {a['scored']} could be judged by the model, "
        f"{a['not_scored']} could not (too little history when it was trained), and "
        f"{a['first_time']} reported for the first time. **{a['flagged']} flagged.**",
        "",
        "A flag means the figure moved much more than this area usually moves between rounds "
        "(see `docs/threshold-policy.md`). It is a question for a reviewer, not a finding: "
        "changes in which sites were reached can move a figure as much as people moving.",
        "",
    ]
    lines += [f"> **Warning.** {w}" for w in r.warnings] + ([""] if r.warnings else [])
    lines += ["## Flagged", ""]
    if r.flagged:
        lines += [
            "| Area | Level | Previous round | This round | Change | Score | Review |",
            "|---|---|--:|--:|--:|--:|---|",
        ]
        for f in r.flagged:
            pct = "" if f["percent_change"] is None else f" ({f['percent_change']:+.1f}%)"
            lines.append(
                f"| {f['area']} | {LEVELS[f['admin_level']]} | {f['prev_idps']:,} "
                f"(round {f['prev_round']}) | {f['idps']:,} | {f['change']:+,}{pct} "
                f"| {f['score']:+.1f} | {f['review']} |"
            )
        lines += ["", "Flag IDs, for `dtm-sentinel review`:", ""]
        lines += [f"- `{f['alert_id']}`" for f in r.flagged]
    else:
        lines.append("None.")
    if r.still_pending:
        lines += ["", "Opened by an earlier check and still waiting, though not flagged now:", ""]
        lines += [f"- `{key}`" for key in r.still_pending]
    if r.day_limits_only:
        lines += [
            "",
            "## Flagged only by the on-the-day limits",
            "",
            "Limits updated every round from the rounds before this one would also flag these. "
            "The production version does not, so they were not opened for review.",
            "",
        ]
        lines += [
            f"- {d['area']} ({LEVELS[d['admin_level']]}), score {d['score']:+.1f}: "
            f"`{d['alert_id']}`"
            for d in r.day_limits_only
        ]
    lines += ["", "## Went quiet", ""]
    if r.went_quiet:
        lines.append("Reported in the previous round but not in this one. Not flagged: a")
        lines.append("missing figure often means access was lost, not that people moved.")
        lines.append("")
        lines += [
            f"- {q['area']}, {LEVELS[q['admin_level']]}, last {q['last_idps']:,} "
            f"in round {q['last_round']}"
            for q in r.went_quiet
        ]
    else:
        lines.append("None.")
    lines += ["", "## Main cause changed", ""]
    if r.cause_changed:
        lines.append("Noted, not flagged: IOM's cause labels are broad and their wording changed.")
        lines.append("")
        lines += [
            f"- {c['area']}, {LEVELS[c['admin_level']]}: {c['from']} to {c['to']}"
            for c in r.cause_changed
        ]
    else:
        lines.append("None.")
    lines += [
        "",
        "## What this report does not claim",
        "",
        "It is not a forecast and not an official IOM figure. A flag is not evidence that "
        "displacement changed; it marks a figure for a person to check. Areas with too little "
        "history are not judged at all.",
        "",
        *_made_with(r),
        "---",
        "",
        CREDIT.format(month=month),
        "",
    ]
    return "\n".join(lines)


def _made_with(r: RoundReport) -> list[str]:
    model, data = r.made_with.get("model"), r.made_with.get("input_data_fingerprint")
    if not model:
        return []
    return [
        f"Made with model fingerprint `{model['fingerprint'][:12]}` and survey data fingerprint "
        f"`{data}`; the `.json` file beside this page has the full record.",
        "",
    ]


def production() -> tuple[Any, str, str]:
    """The model behind the `production` alias, its version, and the data date it learned to."""
    import mlflow

    from dtm_sentinel import train

    client = mlflow.MlflowClient()
    try:
        entry = client.get_model_version_by_alias(train.MODEL, "production")
    except mlflow.exceptions.MlflowException as exc:
        raise DriftError("no version is in production; run `dtm-sentinel promote`") from exc
    model = mlflow.pyfunc.load_model(f"models:/{train.MODEL}@production")
    # A version rebuilt on a clean machine keeps the number it was approved under.
    version = entry.tags.get("approved_version", str(entry.version))
    return model, version, entry.tags.get("data_until", "unknown")
