"""Build a static, offline-ready status site for GitHub Pages (and local file viewing).

Reads only the public outputs (`reports/`, `audit/events.jsonl`, `state/latest_round.json`,
and `lineage.json`), reuses `serve`'s helpers for live audit state, and emits accessible
HTML5 pages plus matching JSON files using relative links only.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dtm_sentinel import audit, bronze, serve

_CSS = """
    :root {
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
      --ok-bg: #ecfdf5;
      --ok-ink: #065f46;
      --ok-border: #047857;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      line-height: 1.5;
      color: var(--ink);
      background: var(--tint);
    }
    .skip-link {
      position: absolute;
      left: -9999px;
      top: 0;
      padding: 0.75rem 1rem;
      background: var(--accent);
      color: #ffffff;
      font-weight: 600;
      text-decoration: none;
      z-index: 100;
    }
    .skip-link:focus { left: 0.5rem; top: 0.5rem; }
    a { color: var(--accent); text-underline-offset: 0.15em; }
    a:focus-visible, .table-wrap:focus-visible {
      outline: 3px solid var(--accent);
      outline-offset: 2px;
    }
    header, main, footer {
      max-width: 72rem;
      margin: 0 auto;
      padding: 1rem 1.25rem;
    }
    header {
      background: var(--surface);
      border-bottom: 1px solid var(--border);
    }
    h1 { margin: 0 0 0.25rem; font-size: 1.75rem; }
    h2 { margin: 2rem 0 0.75rem; font-size: 1.25rem; }
    .subtitle { margin: 0 0 0.75rem; color: var(--muted); }
    nav ul {
      list-style: none;
      display: flex;
      flex-wrap: wrap;
      gap: 1rem;
      margin: 0;
      padding: 0;
    }
    main {
      background: var(--surface);
      border-left: 1px solid var(--border);
      border-right: 1px solid var(--border);
    }
    .summary-strip {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
      gap: 1rem;
      margin: 0.5rem 0 1rem;
    }
    .card {
      border: 1px solid var(--border);
      border-radius: 0.375rem;
      padding: 0.85rem 1rem;
      background: var(--tint);
    }
    .card-label { display: block; font-size: 0.875rem; color: var(--muted); }
    .card-value { display: block; font-size: 1.5rem; font-weight: 700; margin-top: 0.2rem; }
    .table-wrap { overflow-x: auto; }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.9375rem;
    }
    caption {
      text-align: left;
      font-weight: 600;
      margin-bottom: 0.5rem;
      color: var(--ink);
    }
    th, td {
      padding: 0.6rem 0.75rem;
      border-bottom: 1px solid var(--border);
      text-align: left;
      vertical-align: top;
    }
    thead th {
      background: var(--tint);
      border-top: 2px solid var(--ink);
      border-bottom: 2px solid var(--ink);
      white-space: nowrap;
    }
    .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
    .badge {
      display: inline-block;
      padding: 0.15rem 0.5rem;
      font-size: 0.8rem;
      font-weight: 600;
      color: var(--badge-ink);
      background: var(--badge-bg);
      border: 1px solid var(--badge-border);
      border-radius: 0.25rem;
      white-space: nowrap;
    }
    .badge-ok {
      color: var(--ok-ink);
      background: var(--ok-bg);
      border-color: var(--ok-border);
    }
    .state-links {
      list-style: none;
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem 1rem;
      padding: 0;
      margin: 0;
    }
    .notice {
      border-left: 4px solid var(--ink);
      background: var(--tint);
      padding: 0.75rem 1rem;
    }
    code { font-size: 0.85em; }
    footer {
      color: var(--muted);
      font-size: 0.875rem;
      border-top: 1px solid var(--border);
      background: var(--surface);
    }
"""


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _state_payload(
    canonical: str,
    snapshot: serve.Snapshot,
    records: dict[str, dict[str, Any]],
    credit: str,
) -> dict[str, Any]:
    target = serve._normalize(canonical)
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
            item_state = serve._extract_state(str(item.get("area", "")), item.get("admin_level"))
            if serve._normalize(item_state) != target:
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
            item_state = serve._extract_state(str(item.get("area", "")), item.get("admin_level"))
            if serve._normalize(item_state) == target:
                went_quiet.append(dict(item) | {"operation": op, "round": rnd})
        for item in report.data.get("cause_changed", []):
            item_state = serve._extract_state(str(item.get("area", "")), item.get("admin_level"))
            if serve._normalize(item_state) == target:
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
        if serve._normalize(str(rec["state"])) == target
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
        "disclaimer": serve.DISCLAIMER,
        "credit": credit,
    }


def _page_shell(
    title: str,
    subtitle: str,
    nav_items: list[tuple[str, str]],
    body_html: str,
    credit: str,
) -> str:
    esc = serve._esc
    nav_links = "".join(
        f'<li><a href="{esc(href)}">{esc(label)}</a></li>' for href, label in nav_items
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)}</title>
  <style>{_CSS}</style>
</head>
<body>
  <a class="skip-link" href="#main">Skip to main content</a>
  <header>
    <h1>{esc(title)}</h1>
    <p class="subtitle">{esc(subtitle)}</p>
    <nav aria-label="Status page navigation">
      <ul>{nav_links}</ul>
    </nav>
  </header>
  <main id="main">
    {body_html}
    <section aria-labelledby="limits-heading">
      <h2 id="limits-heading">What this page does not claim</h2>
      <p class="notice">{esc(serve.DISCLAIMER)}</p>
    </section>
  </main>
  <footer>
    <p>{esc(credit)}</p>
  </footer>
</body>
</html>
"""


def _render_index(
    snapshot: serve.Snapshot,
    records: dict[str, dict[str, Any]],
    active_states: list[str],
    all_states: list[str],
    generated_at: str,
    credit: str,
) -> str:
    esc = serve._esc
    pending = serve._pending_items(records)

    round_rows = []
    for report in snapshot.reports:
        d = report.data
        areas = d.get("areas", {})
        round_rows.append(
            "<tr>"
            f"<td>{esc(d.get('operation', report.series))}</td>"
            f"<td>{esc(d.get('round'))}</td>"
            f"<td>{esc(d.get('reporting_date'))}</td>"
            f"<td>{esc(d.get('model_version'))}</td>"
            f'<td class="num">{esc(areas.get("flagged", len(d.get("flagged", []))))}</td>'
            f'<td class="num">{esc(len(d.get("went_quiet", [])))}</td>'
            f'<td class="num">{esc(len(d.get("cause_changed", [])))}</td>'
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
        state_slug = bronze.slug(str(item["state"]))
        pending_rows.append(
            "<tr>"
            f'<td><a href="states/{esc(state_slug)}.html">{esc(item["area"])}</a></td>'
            f"<td>{esc(item['reporting_date'])}</td>"
            f'<td class="num">{serve._fmt_int(item["prev_idps"])}</td>'
            f'<td class="num">{serve._fmt_int(item["idps"])}</td>'
            f'<td class="num">{serve._fmt_signed_int(item["change"])}</td>'
            f'<td class="num">{serve._fmt_score(item["score"])}</td>'
            '<td><span class="badge">PENDING_REVIEW</span></td>'
            f"<td><code>{esc(item['alert_id'])}</code></td>"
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

    active_html = (
        '<ul class="state-links">'
        + "".join(
            f'<li><a href="states/{esc(bronze.slug(name))}.html">{esc(name)}</a></li>'
            for name in active_states
        )
        + "</ul>"
        if active_states
        else "<p>No states have entries in the latest reports or audit log.</p>"
    )

    all_html = (
        '<ul class="state-links">'
        + "".join(
            f'<li><a href="states/{esc(bronze.slug(name))}.html">{esc(name)}</a></li>'
            for name in all_states
        )
        + "</ul>"
    )

    body = f"""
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
          <span class="card-value">{len(active_states)}</span>
        </div>
      </div>
      <p class="subtitle">Page built {esc(generated_at)}.</p>
    </section>

    <section aria-labelledby="rounds-heading">
      <h2 id="rounds-heading">Latest rounds checked</h2>
      {rounds_html}
    </section>

    <section aria-labelledby="pending-heading">
      <h2 id="pending-heading">Flags waiting for review</h2>
      <p>
        Decisions are recorded through the command line (<code>dtm-sentinel review</code>) and
        appended to the audit logbook. This page rebuilds after each update.
      </p>
      {pending_html}
    </section>

    <section aria-labelledby="active-states-heading">
      <h2 id="active-states-heading">States in the latest reports</h2>
      {active_html}
    </section>

    <section aria-labelledby="all-states-heading">
      <h2 id="all-states-heading">All states</h2>
      {all_html}
    </section>
    """
    return _page_shell(
        "DTM Sentinel — Displacement Drift Status",
        "Static status page for unusual changes in IOM DTM displacement figures for Nigeria.",
        [("health.json", "Health (JSON)"), ("pending.json", "Pending reviews (JSON)")],
        body,
        credit,
    )


def _render_state(payload: dict[str, Any], slug: str) -> str:
    esc = serve._esc
    state_name = str(payload["state"])
    status = str(payload["status"])
    badge_class = "badge" if status == audit.PENDING else "badge badge-ok"

    flagged_rows = []
    for item in payload["flagged"]:
        decision = item.get("decision")
        decision_text = (
            f"{decision.get('by')} ({decision.get('at')}): {decision.get('reason')}"
            if isinstance(decision, dict)
            else "Waiting for decision"
        )
        notes = item.get("notes", [])
        notes_text = (
            "; ".join(f"{n.get('by')}: {n.get('reason')}" for n in notes) if notes else "None"
        )
        review_status = str(item.get("review", audit.PENDING))
        row_badge = "badge" if review_status == audit.PENDING else "badge badge-ok"
        flagged_rows.append(
            "<tr>"
            f"<td>{esc(item.get('area'))}</td>"
            f"<td>{esc(item.get('round'))}</td>"
            f'<td class="num">{serve._fmt_int(item.get("prev_idps"))}</td>'
            f'<td class="num">{serve._fmt_int(item.get("idps"))}</td>'
            f'<td class="num">{serve._fmt_signed_int(item.get("change"))}</td>'
            f'<td class="num">{serve._fmt_score(item.get("score"))}</td>'
            f'<td><span class="{row_badge}">{esc(review_status)}</span></td>'
            f"<td>{esc(decision_text)}</td>"
            f"<td>{esc(notes_text)}</td>"
            "</tr>"
        )
    flagged_html = (
        '<div class="table-wrap" tabindex="0">'
        "<table>"
        f"<caption>Flagged areas in {esc(state_name)}</caption>"
        "<thead><tr>"
        '<th scope="col">Area</th>'
        '<th scope="col">Round</th>'
        '<th scope="col" class="num">Previous</th>'
        '<th scope="col" class="num">Latest</th>'
        '<th scope="col" class="num">Change</th>'
        '<th scope="col" class="num">Score</th>'
        '<th scope="col">Review</th>'
        '<th scope="col">Decision</th>'
        '<th scope="col">Notes</th>'
        "</tr></thead>"
        f"<tbody>{''.join(flagged_rows)}</tbody>"
        "</table></div>"
        if flagged_rows
        else "<p>No areas in this state were flagged in the latest reports.</p>"
    )

    quiet_items = payload["went_quiet"]
    quiet_html = (
        "<ul>"
        + "".join(
            f"<li>{esc(q.get('area'))} — last {serve._fmt_int(q.get('last_idps'))} "
            f"in round {esc(q.get('last_round'))}</li>"
            for q in quiet_items
        )
        + "</ul>"
        if quiet_items
        else "<p>None.</p>"
    )

    cause_items = payload["cause_changed"]
    cause_html = (
        "<ul>"
        + "".join(
            f"<li>{esc(c.get('area'))}: {esc(c.get('from'))} to {esc(c.get('to'))}</li>"
            for c in cause_items
        )
        + "</ul>"
        if cause_items
        else "<p>None.</p>"
    )

    body = f"""
    <section aria-labelledby="state-summary">
      <h2 id="state-summary">Current status</h2>
      <p><span class="{badge_class}">{esc(status)}</span></p>
      <p>Pending flags waiting for review: <strong>{esc(payload["pending_review"])}</strong>.</p>
    </section>

    <section aria-labelledby="state-flagged">
      <h2 id="state-flagged">Flagged areas</h2>
      {flagged_html}
    </section>

    <section aria-labelledby="state-quiet">
      <h2 id="state-quiet">Went quiet</h2>
      {quiet_html}
    </section>

    <section aria-labelledby="state-cause">
      <h2 id="state-cause">Main cause changed</h2>
      {cause_html}
    </section>
    """
    return _page_shell(
        f"DTM Sentinel — {state_name}",
        f"Latest displacement drift status and review record for {state_name}.",
        [
            ("../index.html", "Back to all states"),
            (f"{slug}.json", "State data (JSON)"),
            ("../pending.json", "Pending reviews (JSON)"),
        ],
        body,
        str(payload["credit"]),
    )


def build_site(
    reports_dir: Path = Path("reports"),
    log_path: Path = Path("audit/events.jsonl"),
    state_path: Path = Path("state/latest_round.json"),
    lineage_path: Path = Path("lineage.json"),
    out_dir: Path = Path("_site"),
) -> dict[str, Any]:
    """Generate the complete static HTML and JSON status site in `out_dir`."""
    snapshot = serve._load_snapshot(reports_dir, log_path, state_path, lineage_path)
    records = serve._group_audit(snapshot.events)
    pending = serve._pending_items(records)
    active = serve._active_states(snapshot, records)
    credit = serve._credit_line(snapshot.reports)
    generated_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    states_dir = out_dir / "states"
    states_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / ".nojekyll").write_text("", encoding="utf-8", newline="\n")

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
    _write_json(
        out_dir / "health.json",
        {
            "status": "ok",
            "service": "dtm-sentinel",
            "version": serve._package_version(),
            "generated_at": generated_at,
            "latest_rounds": snapshot.latest_rounds,
            "reports_available": available,
            "pending_reviews": len(pending),
            "lineage_built_at": snapshot.lineage.get("built_at"),
            "lineage_commit": short_commit,
        },
    )
    _write_json(
        out_dir / "pending.json",
        {"pending_count": len(pending), "items": pending},
    )

    all_states_map: dict[str, str] = {serve._normalize(s): s for s in serve.NIGERIAN_STATES}
    for name in active:
        key = serve._normalize(name)
        all_states_map.setdefault(key, name)
    all_states = sorted(all_states_map.values())

    for name in all_states:
        slug = bronze.slug(name)
        payload = _state_payload(name, snapshot, records, credit)
        _write_json(states_dir / f"{slug}.json", payload)
        (states_dir / f"{slug}.html").write_text(
            _render_state(payload, slug),
            encoding="utf-8",
            newline="\n",
        )

    (out_dir / "index.html").write_text(
        _render_index(snapshot, records, active, all_states, generated_at, credit),
        encoding="utf-8",
        newline="\n",
    )
    return {
        "out_dir": str(out_dir),
        "pending_reviews": len(pending),
        "reports": len(snapshot.reports),
        "state_pages": len(all_states),
    }
