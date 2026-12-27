"""Read-only FastAPI web service for DTM Sentinel drift status and pending reviews.

Reads only the public outputs: `reports/` (latest round JSON per series), `audit/events.jsonl`,
`state/latest_round.json`, and `lineage.json`. Never reads raw `data/`, `mlflow.db`, or `.env`,
and never writes to disk inside HTTP handlers. Each request reads the files fresh so CLI reviews
and new reports show up without restarting the service.
"""

import html
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as installed_version
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse

from dtm_sentinel import audit, drift

# All 36 Nigerian states plus the Federal Capital Territory (FCT).
NIGERIAN_STATES: tuple[str, ...] = (
    "Abia",
    "Adamawa",
    "Akwa Ibom",
    "Anambra",
    "Bauchi",
    "Bayelsa",
    "Benue",
    "Borno",
    "Cross River",
    "Delta",
    "Ebonyi",
    "Edo",
    "Ekiti",
    "Enugu",
    "FCT",
    "Gombe",
    "Imo",
    "Jigawa",
    "Kaduna",
    "Kano",
    "Katsina",
    "Kebbi",
    "Kogi",
    "Kwara",
    "Lagos",
    "Nasarawa",
    "Niger",
    "Ogun",
    "Ondo",
    "Osun",
    "Oyo",
    "Plateau",
    "Rivers",
    "Sokoto",
    "Taraba",
    "Yobe",
    "Zamfara",
)

STATE_ALIASES: dict[str, str] = {
    "abuja": "FCT",
    "federal capital territory": "FCT",
    "fct abuja": "FCT",
}

DISCLAIMER = (
    "A flag is a question for a human reviewer, not a finding. No flag does not prove "
    "displacement was unchanged: areas not covered or with too little history are not judged."
)

_PAREN_STATE = re.compile(r"^.+\(([^()]+)\)$")
_ROUND_FILE = re.compile(r"^round-(\d+)\.json$")
_ALERT_LEVEL = re.compile(r"/a([12])/")


class ServeDataError(ValueError):
    """The saved public records could not be read or parsed."""


@dataclass(frozen=True)
class LoadedReport:
    series: str
    report_file: str
    data: dict[str, Any]


@dataclass(frozen=True)
class Snapshot:
    reports: list[LoadedReport]
    events: list[dict[str, Any]]
    latest_rounds: dict[str, Any]
    lineage: dict[str, Any]


def _normalize(value: str) -> str:
    return re.sub(r"[\s_-]+", " ", value.strip().lower())


STATE_LOOKUP: dict[str, str] = {_normalize(name): name for name in NIGERIAN_STATES} | {
    _normalize(alias): canonical for alias, canonical in STATE_ALIASES.items()
}


def _extract_state(area: str, admin_level: int | None) -> str:
    text = area.strip()
    if admin_level == 1:
        return text
    match = _PAREN_STATE.match(text)
    if match:
        return match.group(1).strip()
    return text


def _level_from_alert_id(alert_id: str) -> int | None:
    match = _ALERT_LEVEL.search(alert_id)
    return int(match.group(1)) if match else None


def _package_version() -> str:
    try:
        return installed_version("dtm-sentinel")
    except PackageNotFoundError:
        return "0.1.0"


def _read_json_object(path: Path, *, required: bool = False) -> dict[str, Any]:
    if not path.exists():
        if required:
            raise ServeDataError(f"{path} is missing")
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ServeDataError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ServeDataError(f"{path} must contain a JSON object")
    return data


def _load_latest_reports(reports_dir: Path) -> list[LoadedReport]:
    if not reports_dir.exists():
        return []
    loaded: list[LoadedReport] = []
    for folder in sorted(p for p in reports_dir.iterdir() if p.is_dir()):
        candidates: list[tuple[int, Path]] = []
        for path in folder.iterdir():
            match = _ROUND_FILE.match(path.name)
            if match and path.is_file():
                candidates.append((int(match.group(1)), path))
        if not candidates:
            continue
        _, latest_path = max(candidates, key=lambda item: item[0])
        data = _read_json_object(latest_path, required=True)
        loaded.append(
            LoadedReport(
                series=folder.name,
                report_file=f"{folder.name}/{latest_path.name}",
                data=data,
            )
        )
    return loaded


def _load_snapshot(
    reports_dir: Path, log_path: Path, state_path: Path, lineage_path: Path
) -> Snapshot:
    try:
        events = audit.read(log_path)
    except (OSError, audit.AuditError) as exc:
        raise ServeDataError(str(exc)) from exc
    reports = _load_latest_reports(reports_dir)
    latest_rounds = _read_json_object(state_path)
    lineage = _read_json_object(lineage_path)
    return Snapshot(
        reports=reports,
        events=events,
        latest_rounds=latest_rounds,
        lineage=lineage,
    )


def _group_audit(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Build live flag state, decision metadata, notes, and event history from audit JSONL."""
    records: dict[str, dict[str, Any]] = {}
    for event in events:
        alert_id = str(event.get("alert_id", ""))
        if not alert_id:
            continue
        kind = event.get("event")
        if kind == "opened":
            area = str(event.get("area", ""))
            level = _level_from_alert_id(alert_id)
            records[alert_id] = {
                "alert_id": alert_id,
                "area": area,
                "state": _extract_state(area, level),
                "status": audit.PENDING,
                "opened_at": event.get("at"),
                "reporting_date": event.get("reporting_date"),
                "prev_round": event.get("prev_round"),
                "prev_idps": event.get("prev_idps"),
                "idps": event.get("idps"),
                "change": event.get("change"),
                "score": event.get("score"),
                "model_version": event.get("model_version"),
                "decision": None,
                "notes": [],
                "events": [event],
            }
            continue
        record = records.get(alert_id)
        if record is None:
            continue
        record["events"].append(event)
        if kind == "decided":
            record["status"] = str(event.get("status", record["status"]))
            record["decision"] = {
                "by": event.get("by"),
                "at": event.get("at"),
                "reason": event.get("reason"),
            }
        elif kind == "note":
            record["notes"].append(
                {
                    "by": event.get("by"),
                    "at": event.get("at"),
                    "reason": event.get("reason"),
                }
            )
    return records


def _known_states(snapshot: Snapshot, records: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Combine official Nigerian states with any states present in reports or audit events."""
    known = dict(STATE_LOOKUP)
    for report in snapshot.reports:
        for section in ("flagged", "went_quiet", "cause_changed"):
            for item in report.data.get(section, []):
                state_name = _extract_state(str(item.get("area", "")), item.get("admin_level"))
                key = _normalize(state_name)
                if key and key not in known:
                    known[key] = state_name
    for record in records.values():
        state_name = str(record.get("state", ""))
        key = _normalize(state_name)
        if key and key not in known:
            known[key] = state_name
    return known


def _resolve_state(query: str, known: dict[str, str]) -> str:
    canonical = known.get(_normalize(query))
    if canonical is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Unknown state {query!r}. Expected a Nigerian state name (for example "
                "'Yobe', 'Borno', or 'FCT')."
            ),
        )
    return canonical


def _credit_line(reports: list[LoadedReport]) -> str:
    timestamps = [
        str(r.data["checked_at"])
        for r in reports
        if isinstance(r.data.get("checked_at"), str) and len(str(r.data["checked_at"])) >= 10
    ]
    if timestamps:
        month = date.fromisoformat(max(timestamps)[:10]).strftime("%B %Y")
    else:
        month = datetime.now(UTC).strftime("%B %Y")
    return drift.CREDIT.format(month=month)


def _review_command(alert_id: str) -> str:
    return f'uv run dtm-sentinel review {alert_id} --confirm --reviewer YOUR_ID --reason "..."'


def _pending_items(
    records: dict[str, dict[str, Any]], *, state_filter: str | None = None
) -> list[dict[str, Any]]:
    target = _normalize(state_filter) if state_filter is not None else None
    items: list[dict[str, Any]] = []
    for record in records.values():
        if record["status"] != audit.PENDING:
            continue
        if target is not None and _normalize(str(record["state"])) != target:
            continue
        alert_id = str(record["alert_id"])
        items.append(
            {
                "alert_id": alert_id,
                "area": record["area"],
                "state": record["state"],
                "reporting_date": record["reporting_date"],
                "prev_round": record["prev_round"],
                "prev_idps": record["prev_idps"],
                "idps": record["idps"],
                "change": record["change"],
                "score": record["score"],
                "model_version": record["model_version"],
                "opened_at": record["opened_at"],
                "notes": record["notes"],
                "review_command": _review_command(alert_id),
            }
        )
    return items


def _active_states(snapshot: Snapshot, records: dict[str, dict[str, Any]]) -> list[str]:
    """States that appear in the latest reports or audit log, sorted alphabetically."""
    found: dict[str, str] = {}
    for report in snapshot.reports:
        for section in ("flagged", "went_quiet", "cause_changed"):
            for item in report.data.get(section, []):
                state_name = _extract_state(str(item.get("area", "")), item.get("admin_level"))
                key = _normalize(state_name)
                if key:
                    found[key] = STATE_LOOKUP.get(key, state_name)
    for record in records.values():
        key = _normalize(str(record["state"]))
        if key:
            found[key] = STATE_LOOKUP.get(key, str(record["state"]))
    return sorted(found.values())


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _fmt_int(value: Any) -> str:
    if isinstance(value, (int, float)):
        return f"{int(value):,}"
    return _esc(value)


def _fmt_signed_int(value: Any) -> str:
    if isinstance(value, (int, float)):
        return f"{int(value):+,}"
    return _esc(value)


def _fmt_score(value: Any) -> str:
    if isinstance(value, (int, float)):
        return f"{float(value):+.1f}"
    return _esc(value)


def _render_html(snapshot: Snapshot, records: dict[str, dict[str, Any]]) -> str:
    pending = _pending_items(records)
    states = _active_states(snapshot, records)
    credit = _credit_line(snapshot.reports)

    round_rows = []
    for report in snapshot.reports:
        d = report.data
        areas = d.get("areas", {})
        round_rows.append(
            "<tr>"
            f"<td>{_esc(d.get('operation', report.series))}</td>"
            f"<td>{_esc(d.get('round'))}</td>"
            f"<td>{_esc(d.get('reporting_date'))}</td>"
            f"<td>{_esc(d.get('model_version'))}</td>"
            f'<td class="num">{_esc(areas.get("flagged", len(d.get("flagged", []))))}</td>'
            f'<td class="num">{_esc(len(d.get("went_quiet", [])))}</td>'
            f'<td class="num">{_esc(len(d.get("cause_changed", [])))}</td>'
            "</tr>"
        )
    rounds_html = (
        '<div class="table-wrap" tabindex="0">'
        "<table>"
        "<caption>Latest survey round checked per series</caption>"
        "<thead><tr>"
        '<th scope="col">Series</th>'
        '<th scope="col">Round</th>'
        '<th scope="col">Reporting date</th>'
        '<th scope="col">Model version</th>'
        '<th scope="col" class="num">Flagged</th>'
        '<th scope="col" class="num">Went quiet</th>'
        '<th scope="col" class="num">Cause changed</th>'
        "</tr></thead>"
        f"<tbody>{''.join(round_rows)}</tbody>"
        "</table></div>"
        if round_rows
        else "<p>No round reports are available yet.</p>"
    )

    pending_rows = []
    for item in pending:
        state_url = f"/drift-status/{quote(str(item['state']), safe='')}"
        pending_rows.append(
            "<tr>"
            f'<td><a href="{_esc(state_url)}">{_esc(item["area"])}</a></td>'
            f"<td>{_esc(item['reporting_date'])}</td>"
            f'<td class="num">{_fmt_int(item["prev_idps"])}</td>'
            f'<td class="num">{_fmt_int(item["idps"])}</td>'
            f'<td class="num">{_fmt_signed_int(item["change"])}</td>'
            f'<td class="num">{_fmt_score(item["score"])}</td>'
            '<td><span class="badge">PENDING_REVIEW</span></td>'
            f"<td><code>{_esc(item['alert_id'])}</code></td>"
            "</tr>"
        )
    pending_html = (
        '<div class="table-wrap" tabindex="0">'
        "<table>"
        f"<caption>{len(pending)} flag(s) waiting for human review</caption>"
        "<thead><tr>"
        '<th scope="col">Area</th>'
        '<th scope="col">Reporting date</th>'
        '<th scope="col" class="num">Previous</th>'
        '<th scope="col" class="num">Latest</th>'
        '<th scope="col" class="num">Change</th>'
        '<th scope="col" class="num">Score</th>'
        '<th scope="col">Status</th>'
        '<th scope="col">Flag ID</th>'
        "</tr></thead>"
        f"<tbody>{''.join(pending_rows)}</tbody>"
        "</table></div>"
        if pending_rows
        else "<p>No flags are currently waiting for review.</p>"
    )

    if states:
        state_links = "".join(
            f'<li><a href="/drift-status/{_esc(quote(name, safe=""))}">{_esc(name)}</a></li>'
            for name in states
        )
        states_html = f'<ul class="state-links">{state_links}</ul>'
    else:
        states_html = "<p>No state entries appear in the current reports or audit log.</p>"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>DTM Sentinel — Displacement Drift Status</title>
  <style>
    :root {{
      color-scheme: light;
      --ink: #111827;
      --muted: #374151;
      --surface: #ffffff;
      --tint: #f8fafc;
      --border: #cbd5e1;
      --accent: #0b57d0;
      --badge-bg: #fef3c7;
      --badge-ink: #78350f;
      --badge-border: #b45309;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      line-height: 1.5;
      color: var(--ink);
      background: var(--tint);
    }}
    .skip-link {{
      position: absolute;
      left: -9999px;
      top: 0;
      padding: 0.75rem 1rem;
      background: var(--accent);
      color: #ffffff;
      font-weight: 600;
      text-decoration: none;
      z-index: 100;
    }}
    .skip-link:focus {{ left: 0.5rem; top: 0.5rem; }}
    a {{ color: var(--accent); text-underline-offset: 0.15em; }}
    a:focus-visible, .table-wrap:focus-visible {{
      outline: 3px solid var(--accent);
      outline-offset: 2px;
    }}
    header, main, footer {{
      max-width: 72rem;
      margin: 0 auto;
      padding: 1rem 1.25rem;
    }}
    header {{
      background: var(--surface);
      border-bottom: 1px solid var(--border);
    }}
    h1 {{ margin: 0 0 0.25rem; font-size: 1.75rem; }}
    h2 {{ margin: 2rem 0 0.75rem; font-size: 1.25rem; }}
    .subtitle {{ margin: 0 0 0.75rem; color: var(--muted); }}
    nav ul {{
      list-style: none;
      display: flex;
      flex-wrap: wrap;
      gap: 1rem;
      margin: 0;
      padding: 0;
    }}
    main {{
      background: var(--surface);
      border-left: 1px solid var(--border);
      border-right: 1px solid var(--border);
    }}
    .summary-strip {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
      gap: 1rem;
      margin: 0.5rem 0 1rem;
    }}
    .card {{
      border: 1px solid var(--border);
      border-radius: 0.375rem;
      padding: 0.85rem 1rem;
      background: var(--tint);
    }}
    .card-label {{ display: block; font-size: 0.875rem; color: var(--muted); }}
    .card-value {{ display: block; font-size: 1.5rem; font-weight: 700; margin-top: 0.2rem; }}
    .table-wrap {{ overflow-x: auto; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.9375rem;
    }}
    caption {{
      text-align: left;
      font-weight: 600;
      margin-bottom: 0.5rem;
      color: var(--ink);
    }}
    th, td {{
      padding: 0.6rem 0.75rem;
      border-bottom: 1px solid var(--border);
      text-align: left;
      vertical-align: top;
    }}
    thead th {{
      background: var(--tint);
      border-top: 2px solid var(--ink);
      border-bottom: 2px solid var(--ink);
      white-space: nowrap;
    }}
    .num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.5rem;
      font-size: 0.8rem;
      font-weight: 600;
      color: var(--badge-ink);
      background: var(--badge-bg);
      border: 1px solid var(--badge-border);
      border-radius: 0.25rem;
      white-space: nowrap;
    }}
    .state-links {{
      list-style: none;
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem 1rem;
      padding: 0;
      margin: 0;
    }}
    .notice {{
      border-left: 4px solid var(--ink);
      background: var(--tint);
      padding: 0.75rem 1rem;
    }}
    code {{ font-size: 0.85em; }}
    footer {{
      color: var(--muted);
      font-size: 0.875rem;
      border-top: 1px solid var(--border);
      background: var(--surface);
    }}
  </style>
</head>
<body>
  <a class="skip-link" href="#main">Skip to main content</a>
  <header>
    <h1>DTM Sentinel — Displacement Drift Status</h1>
    <p class="subtitle">
      Read-only status view of unusual changes in IOM DTM displacement figures for Nigeria.
    </p>
    <nav aria-label="Service links">
      <ul>
        <li><a href="/health">Health check (JSON)</a></li>
        <li><a href="/pending">Pending reviews (JSON)</a></li>
        <li><a href="/docs">API reference</a></li>
      </ul>
    </nav>
  </header>
  <main id="main">
    <section aria-labelledby="summary-heading">
      <h2 id="summary-heading">Summary</h2>
      <div class="summary-strip">
        <div class="card">
          <span class="card-label">Series reported</span>
          <span class="card-value">{len(snapshot.reports)}</span>
        </div>
        <div class="card">
          <span class="card-label">Flags waiting for review</span>
          <span class="card-value">{len(pending)}</span>
        </div>
        <div class="card">
          <span class="card-label">States with entries</span>
          <span class="card-value">{len(states)}</span>
        </div>
      </div>
    </section>

    <section aria-labelledby="rounds-heading">
      <h2 id="rounds-heading">Latest rounds checked</h2>
      {rounds_html}
    </section>

    <section aria-labelledby="pending-heading">
      <h2 id="pending-heading">Flags waiting for review</h2>
      <p>
        Decisions are recorded through the command line (<code>dtm-sentinel review</code>) and
        appended to the audit logbook. This page updates on refresh.
      </p>
      {pending_html}
    </section>

    <section aria-labelledby="states-heading">
      <h2 id="states-heading">Check status by state</h2>
      <p>
        Open a state link for its JSON status, or query <code>/drift-status/&lt;state&gt;</code>
        for any Nigerian state.
      </p>
      {states_html}
    </section>

    <section aria-labelledby="limits-heading">
      <h2 id="limits-heading">What this page does not claim</h2>
      <p class="notice">{_esc(DISCLAIMER)}</p>
    </section>
  </main>
  <footer>
    <p>{_esc(credit)}</p>
  </footer>
</body>
</html>
"""


def create_app(
    reports_dir: Path | None = None,
    log_path: Path | None = None,
    state_path: Path | None = None,
    lineage_path: Path | None = None,
) -> FastAPI:
    """Create the read-only FastAPI app pointing at the given public record paths."""
    reports = reports_dir or Path(os.environ.get("DTM_REPORTS_DIR", "reports"))
    log = log_path or Path(os.environ.get("DTM_AUDIT_LOG", "audit/events.jsonl"))
    state = state_path or Path(os.environ.get("DTM_STATE_PATH", "state/latest_round.json"))
    lineage = lineage_path or Path(os.environ.get("DTM_LINEAGE_PATH", "lineage.json"))

    service = FastAPI(
        title="DTM Sentinel",
        version=_package_version(),
        description="Read-only drift status and pending-review view for Nigerian DTM IDP figures.",
    )

    def _safe_load() -> tuple[Snapshot, dict[str, dict[str, Any]]]:
        snapshot = _load_snapshot(reports, log, state, lineage)
        return snapshot, _group_audit(snapshot.events)

    @service.get("/health")
    def health() -> JSONResponse:
        try:
            snapshot, records = _safe_load()
        except ServeDataError as exc:
            return JSONResponse(
                status_code=503,
                content={"status": "degraded", "service": "dtm-sentinel", "error": str(exc)},
            )
        available = [
            {
                "series": r.series,
                "operation": r.data.get("operation", r.series),
                "round": r.data.get("round"),
                "reporting_date": r.data.get("reporting_date"),
                "checked_at": r.data.get("checked_at"),
                "model_version": r.data.get("model_version"),
                "flagged": r.data.get("areas", {}).get("flagged", len(r.data.get("flagged", []))),
                "went_quiet": len(r.data.get("went_quiet", [])),
            }
            for r in snapshot.reports
        ]
        raw_commit = snapshot.lineage.get("git_commit")
        short_commit = raw_commit[:7] if isinstance(raw_commit, str) else None
        return JSONResponse(
            status_code=200,
            content={
                "status": "ok",
                "service": "dtm-sentinel",
                "version": _package_version(),
                "latest_rounds": snapshot.latest_rounds,
                "reports_available": available,
                "pending_reviews": len(_pending_items(records)),
                "lineage_built_at": snapshot.lineage.get("built_at"),
                "lineage_commit": short_commit,
            },
        )

    @service.get("/drift-status/{state_name}")
    def drift_status(state_name: str) -> dict[str, Any]:
        try:
            snapshot, records = _safe_load()
        except ServeDataError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        canonical = _resolve_state(state_name, _known_states(snapshot, records))
        target = _normalize(canonical)

        reports_checked = [
            {
                "series": r.series,
                "operation": r.data.get("operation", r.series),
                "round": r.data.get("round"),
                "reporting_date": r.data.get("reporting_date"),
                "checked_at": r.data.get("checked_at"),
                "model_version": r.data.get("model_version"),
                "report_file": r.report_file,
            }
            for r in snapshot.reports
        ]

        flagged: list[dict[str, Any]] = []
        went_quiet: list[dict[str, Any]] = []
        cause_changed: list[dict[str, Any]] = []
        for report in snapshot.reports:
            op = report.data.get("operation", report.series)
            rnd = report.data.get("round")
            rep_date = report.data.get("reporting_date")
            for item in report.data.get("flagged", []):
                item_state = _extract_state(str(item.get("area", "")), item.get("admin_level"))
                if _normalize(item_state) != target:
                    continue
                alert_id = str(item.get("alert_id", ""))
                live = records.get(alert_id)
                enriched = dict(item)
                enriched["operation"] = op
                enriched["round"] = rnd
                enriched["reporting_date"] = rep_date
                if live is not None:
                    enriched["review"] = live["status"]
                    enriched["decision"] = live["decision"]
                    enriched["notes"] = live["notes"]
                else:
                    enriched["decision"] = None
                    enriched["notes"] = []
                flagged.append(enriched)
            for item in report.data.get("went_quiet", []):
                item_state = _extract_state(str(item.get("area", "")), item.get("admin_level"))
                if _normalize(item_state) == target:
                    went_quiet.append(dict(item) | {"operation": op, "round": rnd})
            for item in report.data.get("cause_changed", []):
                item_state = _extract_state(str(item.get("area", "")), item.get("admin_level"))
                if _normalize(item_state) == target:
                    cause_changed.append(dict(item) | {"operation": op, "round": rnd})

        audit_history = [
            {
                "alert_id": rec["alert_id"],
                "area": rec["area"],
                "status": rec["status"],
                "opened_at": rec["opened_at"],
                "reporting_date": rec["reporting_date"],
                "score": rec["score"],
                "change": rec["change"],
                "events": rec["events"],
            }
            for rec in records.values()
            if _normalize(str(rec["state"])) == target
        ]

        pending_count = sum(1 for rec in audit_history if rec["status"] == audit.PENDING)
        if pending_count > 0:
            overall = audit.PENDING
        elif flagged or any(
            rec["status"] in (audit.CONFIRMED, audit.DISMISSED) for rec in audit_history
        ):
            overall = "ALL_REVIEWED"
        else:
            overall = "NO_FLAGS"

        return {
            "state": canonical,
            "status": overall,
            "pending_review": pending_count,
            "reports_checked": reports_checked,
            "flagged": flagged,
            "went_quiet": went_quiet,
            "cause_changed": cause_changed,
            "audit_history": audit_history,
            "disclaimer": DISCLAIMER,
            "credit": _credit_line(snapshot.reports),
        }

    @service.get("/pending")
    def pending(
        state_query: str | None = Query(default=None, alias="state"),
    ) -> dict[str, Any]:
        try:
            snapshot, records = _safe_load()
        except ServeDataError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        canonical: str | None = None
        if state_query is not None:
            canonical = _resolve_state(state_query, _known_states(snapshot, records))
        items = _pending_items(records, state_filter=canonical)
        return {"pending_count": len(items), "items": items}

    @service.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        try:
            snapshot, records = _safe_load()
        except ServeDataError as exc:
            error_html = (
                '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
                "<title>DTM Sentinel — Service Degraded</title></head>"
                f"<body><main><h1>Service degraded</h1><p>{_esc(exc)}</p></main></body></html>"
            )
            return HTMLResponse(status_code=503, content=error_html)
        return HTMLResponse(status_code=200, content=_render_html(snapshot, records))

    return service


app = create_app()
