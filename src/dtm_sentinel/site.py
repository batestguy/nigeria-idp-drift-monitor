"""Build a static, offline-ready status site for GitHub Pages (and local file viewing).

Reads only the public outputs (`reports/`, `audit/events.jsonl`, `state/latest_round.json`,
and `lineage.json`), reuses `serve`'s helpers for live audit state, and emits accessible
HTML5 pages plus matching JSON files using relative links only.
"""

import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from dtm_sentinel import audit, brief, bronze, news, serve

_REGIONS = json.loads(Path(__file__).with_name("nigeria.json").read_text(encoding="utf8"))
_CSS = Path(__file__).with_name("dashboard.css").read_text(encoding="utf8")
_CHAT = Path(__file__).with_name("chat.js").read_text(encoding="utf8")
_FILTER = Path(__file__).with_name("filters.js").read_text(encoding="utf8")


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _approved(item: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in item.items() if key in serve.ITEM_FIELDS}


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
            enriched = _approved(item)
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
                went_quiet.append(_approved(item) | {"operation": op, "round": rnd})
        for item in report.data.get("cause_changed", []):
            item_state = serve._extract_state(str(item.get("area", "")), item.get("admin_level"))
            if serve._normalize(item_state) == target:
                cause_changed.append(_approved(item) | {"operation": op, "round": rnd})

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


def _shell(
    title: str,
    body: str,
    home: str,
    links: list[tuple[str, str]],
    credit: str,
    *,
    overview: bool = False,
) -> str:
    esc = serve._esc
    sources = "".join(f'<a href="{esc(url)}">{esc(label)} ↗</a>' for url, label in links)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · DTM Sentinel</title>
<meta name="description" content="Unusual changes in displacement survey figures for Nigeria,
 listed for human review. Not official IOM findings.">
<link rel="icon" href="data:,">
<style>{_CSS}</style>
</head>
<body>
<a class="skip-link" href="#main">Skip to main content</a>
<header><nav aria-label="Main">
<a class="brand" href="{home}">
<svg aria-hidden="true" width="34" height="34" viewBox="0 0 36 36" fill="none">
<circle cx="18" cy="18" r="15" stroke="#ff637b" stroke-width="2"/>
<path d="M2 18h9l4-8 6 16 4-8h9" stroke="white" stroke-width="2.4" stroke-linejoin="round"/>
</svg>DTM Sentinel</a>
<a href="{home}#queue">Review queue</a><a href="{home}#states">States</a>
<a href="{home}#rounds">Survey rounds</a>
<a href="{home}#news">News</a>
<span class="country">Nigeria</span></nav></header>
<main id="main">
{body}
</main>
<footer class="{"photo" if overview else ""}">
<div><p>{esc(credit)}</p>{_CREDITS if overview else ""}</div>
<div>{sources}</div>
</footer>
</body></html>"""


def error_page(status: int) -> str:
    title = "State not found" if status == 404 else "Reports temporarily unavailable"
    return _shell(title, f'<h1>{title}</h1><a href="/">Return to the dashboard</a>', "/", [], "")


def _date(value: Any) -> str:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").strftime("%d %b %Y")
    except ValueError:
        return serve._esc(value) or "Undated"


def _survey_age(rounds: dict[str, Any], today: date) -> str:
    """Say how old the figures are at the top of the page, before anyone reads a number."""
    parts = []
    for name, row in rounds.items():
        try:
            day = date.fromisoformat(str(row["reporting_date"]))
        except (KeyError, TypeError, ValueError):
            continue
        months = max(0, round((today - day).days / 30.44))
        ago = "this month" if months == 0 else f"{months} month{'s' * (months > 1)} ago"
        parts.append(f"<li><b>{_date(day)}</b> {serve._esc(name)} <span>({ago})</span></li>")
    if not parts:
        return ""
    return (
        '<div class="survey-age"><p>These are survey figures, not live counts. '
        f"Latest surveys:</p><ul>{''.join(parts)}</ul></div>"
    )


def _overview(pending: list[dict[str, Any]], counts: dict[str, int], links: dict[str, str]) -> str:
    """Compare the largest individual changes. The map covers the full queue."""
    esc = serve._esc
    if not pending:
        return ""
    ranked = sorted(pending, key=lambda f: abs(f["change"] or 0), reverse=True)[:6]
    peak = abs(ranked[0]["change"] or 0) or 1
    bars = []
    for item in ranked:
        delta = item["change"] or 0
        state = str(item["state"])
        area = str(item["area"]).removesuffix(f" ({state})")
        direction = "up" if delta >= 0 else "down"
        bars.append(f"""<li class="{direction}">
        <a href="{links[state]}">{esc(area)}</a>
        <span aria-hidden="true"><i style="width:{abs(delta) * 50 / peak:.2f}%"></i></span>
        <b>{serve._fmt_signed_int(item["change"])}</b></li>""")

    paths = []
    for name, shape in _REGIONS.items():
        n = counts.get(name, 0)
        label = f"{name} · {n} pending"
        marker = f'<text x="{shape["x"]}" y="{shape["y"]}">{n}</text>' if n else ""
        paths.append(f"""<a href="{links[name]}" aria-label="{esc(label)}"
        class="level-{min(n, 2)}"><title>{esc(label)}</title>
        <path d="{shape["path"]}"/>{marker}</a>""")
    return f"""
    <div class="overview">
    <section class="changes">
    <h2>Largest changes</h2>
    <p>Change in reported counts · {len(bars)} of {len(pending)} pending</p>
    <ol>{"".join(bars)}</ol>
    <div class="key"><span class="down">Decrease</span><span class="up">Increase</span></div>
    </section>
    <section class="geography">
    <div class="line"><h2>Pending reviews by state</h2>
    <a href="#ranked">List view ↓</a></div>
    <svg viewBox="0 0 816 666" role="group" aria-label="Nigeria, pending reviews by state">
    {"".join(paths)}</svg>
    <div class="key"><span class="none">None</span><span class="one">1 review</span>
    <span class="many">2 or more</span></div>
    </section></div>"""


_CREDITS = """
<details class="credits"><summary>Data, map and photo credits</summary>
<p>Local area totals for Lake Chad Basin Crisis rounds 51 and 52 match the
<a href="https://data.humdata.org/dataset/nigeria-site-assessment-data">Nigeria Site Assessment
data</a> that IOM publishes under
<a href="https://creativecommons.org/licenses/by/4.0/">CC BY</a>. The changes, scores and flags
were calculated by this project. IOM has not reviewed or endorsed them.</p>
<p>State boundaries adapted from
<a href="https://www.naturalearthdata.com/about/terms-of-use/">Natural Earth</a>
(public domain). Shading shows open reviews, not security risk.</p>
<p>Historical photographs from Maiduguri provide context only.
The images are cropped and tinted for display.</p>
<p><a href="https://commons.wikimedia.org/wiki/File:IDP_Camp_Maiduguri_Borno_State_Nigeria.jpg">
IDP Camp Maiduguri Borno State Nigeria</a> and
<a href="https://commons.wikimedia.org/wiki/File:An_IDP_Camp_Maiduguri_Borno_State_Nigeria.jpg">
An IDP Camp Maiduguri Borno State Nigeria</a> · Ifeatu Nnaobi, 2018.
Both photos and their adapted displays are licensed under
<a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>.</p>
<p><a href="https://commons.wikimedia.org/wiki/File:Civilian_Joint_Force_members_patrol_in_Maiduguri.jpg">
Civilian Joint Force members patrol in Maiduguri</a> · C. Oduah, Voice of America,
2016. Public domain in the United States.</p></details>
"""


def _context(pending: list[dict[str, Any]], rounds: dict[str, Any]) -> str:
    esc = serve._esc
    items = news.load_news()
    data = brief.evidence(pending, items, rounds)
    assisted, parts = brief.interpret(data)
    method = "AI-assisted summary" if assisted else "Rule-based summary"
    reviewed = json.loads(Path(__file__).with_name("reviewed.json").read_text(encoding="utf8"))
    if reviewed["input"] == brief.fingerprint(data) and reviewed["articles"] == items[:3]:
        parts = reviewed["sections"]
        method = "DeepSeek &middot; Edited summary"
    survey_dates = [
        f"{name} - Round {row['round']} ({_date(row.get('reporting_date'))})"
        for name, row in rounds.items()
        if isinstance(row, dict) and "round" in row
    ]
    groups = [
        ("Latest survey rounds", survey_dates or ["No rounds recorded yet."]),
        ("Changes awaiting review", parts["changes"]),
        ("What the numbers mean", parts["meaning"]),
        ("In the news", parts["news"]),
    ]
    sections = "".join(
        f"<div><h3>{title}</h3><ul>"
        + "".join(f"<li>{esc(line)}</li>" for line in lines)
        + "</ul></div>"
        for title, lines in groups
    )
    stories = "".join(
        f'<li><small>{esc(item["source"])} · <time datetime="{esc(item["date"])}">'
        f"{_date(item['date'])}</time></small>"
        f'<a href="{esc(item["url"])}" rel="noreferrer">{esc(item["title"])} ↗</a></li>'
        for item in items[:3]
    )
    headlines = f"<ul>{stories}</ul>" if stories else "<p>No recent headlines available.</p>"
    return f"""
    <section id="brief">
    <div class="line"><h2>AI IDP Monitor</h2><small>{method}</small></div>
    <div class="digest">{sections}</div>
    </section>
    <div class="context">
    <section id="news"><h2>Displacement news in Nigeria</h2>
    <p>Selected reports from Nigerian newsrooms. Publication dates may differ
    from the survey dates.</p>
    {headlines}</section>
    <section id="chat" aria-labelledby="chat-title">
    <div class="byline">
    <img src="images/journalist.png" width="76" height="76" loading="lazy"
         alt="Illustration of Amina wearing a plum hijab">
    <div><h2 id="chat-title">Amina</h2>
    <small>AI data journalist &middot; DeepSeek</small></div></div>
    <p>Hello, I&rsquo;m Amina. I can help you compare places, understand why a change
    was flagged or put a headline in context. Which area would you like to explore?</p>
    <noscript>Enable JavaScript to ask a question.</noscript>
    <div class="conversation" hidden>
    <div class="messages" role="log" aria-label="Conversation with Amina" tabindex="0"></div>
    <form autocomplete="off">
    <input aria-label="Message Amina" maxlength="400" required
      placeholder="Ask about a place or survey" autocomplete="off">
    <button type="submit">Send</button></form>
    <small aria-live="polite" class="remaining"></small>
    <small class="privacy">DeepSeek receives the conversation with each question.
    Leave out personal details. Reloading clears this chat from your browser. To share the
    free questions fairly, your network address is turned into one of 65,536 group numbers,
    and only that number is kept until the next day&rsquo;s first chat.</small></div>
    </section></div>
    <section id="guide" aria-label="Survey definitions">
    <div><img src="images/quarters.jpg" alt="Shelters at a displacement camp in Maiduguri"
         width="1280" height="853" loading="lazy">
    <small>Maiduguri, Borno · 2018 · Ifeatu Nnaobi</small></div><div>
    <p>Each round counts people recorded as internally displaced. A rise or fall can reflect
    people moving, a change in survey coverage, or both.</p>
    <p>{esc(serve.DISCLAIMER)}</p>
    <details><summary>How to interpret a score</summary>
    <p>The score compares a change with the area's usual variation. A positive score means
    an increase and a negative score means a decrease. The farther from zero, the more
    unusual the change. For example, −4 is a more unusual change than +2.</p></details>
    </div></section>
    """


def _render_index(
    snapshot: serve.Snapshot,
    records: dict[str, dict[str, Any]],
    all_states: list[str],
    generated_at: str | None,
    credit: str,
) -> str:
    esc = serve._esc
    pending = serve._pending_items(records)
    static = generated_at is not None
    home = "index.html" if static else "/"

    def url(state: str) -> str:
        if static:
            return f"states/{esc(bronze.slug(state))}.html"
        return "/states/" + quote(state, safe="")

    counts: dict[str, int] = {}
    rows = []
    peak = max([abs(x["change"] or 0) for x in pending] + [1])
    for item in pending:
        state = str(item["state"])
        counts[state] = counts.get(state, 0) + 1
        area = str(item["area"]).removesuffix(f" ({state})")
        delta = item["change"] or 0
        direction = "up" if delta > 0 else "down" if delta < 0 else "flat"
        rows.append(f"""
        <tr data-direction="{direction}" data-place="{esc(area)} {esc(state)}">
        <td><a href="{url(state)}">{esc(area)}</a><small>{esc(state)}</small>
        <small class="compact-date">{_date(item["reporting_date"])}</small></td>
        <td class="date">{_date(item["reporting_date"])}</td>
        <td class="previous">{serve._fmt_int(item["prev_idps"])}</td>
        <td class="latest">{serve._fmt_int(item["idps"])}
        <small class="compact-prev">Prev. {serve._fmt_int(item["prev_idps"])}</small></td>
        <td class="{direction} delta">{serve._fmt_signed_int(item["change"])}
        <span class="axis" aria-hidden="true">
        <i style="width:{abs(delta) * 50 / peak:.2f}%"></i></span></td>
        <td class="score">{serve._fmt_score(item["score"])}</td>
        </tr>""")
    rounds = []
    for report in snapshot.reports:
        d = report.data
        flagged = d.get("areas", {}).get("flagged", len(d.get("flagged", [])))
        rounds.append(f"""<article>
        <div class="line"><strong>Round {esc(d.get("round"))}</strong>
        <time>{_date(d.get("reporting_date"))}</time></div>
        <h3>{esc(d.get("operation", report.series))}</h3>
        <div class="stats"><span><b>{esc(flagged)}</b> Flagged</span>
        <span><b>{len(d.get("went_quiet", []))}</b> Went quiet</span>
        <span><b>{len(d.get("cause_changed", []))}</b> Cause changed</span></div>
        <details><summary>Round details</summary>
        <p>Model version {esc(d.get("model_version"))}. Areas that went quiet reported
        in the previous round only. Cause changes refer to the main reason for displacement.</p>
        </details></article>""")
    states = "".join(f'<a href="{url(name)}">{esc(name)}<span>↗</span></a>' for name in all_states)
    ranked = "".join(
        f'<a href="{url(name)}">{esc(name)}<b>{count}</b></a>'
        for name, count in sorted(counts.items(), key=lambda x: (-x[1], x[0]))
    )
    controls = """<div class="filters" hidden>
    <label><svg aria-hidden="true" width="18" height="18" viewBox="0 0 20 20"
    stroke="currentColor" stroke-width="1.7" fill="none"><circle cx="8" cy="8" r="6"/>
    <path d="M13 13l5 5"/></svg>
    <input type="search" aria-label="Search area or state"
      placeholder="Search area or state"></label>
    <div role="group" aria-label="Change direction">
    <button data-filter="all" aria-pressed="true">All</button>
    <button data-filter="up" aria-pressed="false">Increases</button>
    <button data-filter="down" aria-pressed="false">Decreases</button></div></div>"""
    table = (
        f"""{controls}
    <table><caption>People recorded by area · PENDING_REVIEW</caption>
    <thead><tr><th scope="col">Area</th><th scope="col" class="date">Survey date</th>
    <th scope="col" class="previous">Previous</th><th scope="col">Latest</th>
    <th scope="col">Change</th><th scope="col">Score</th></tr></thead>
    <tbody>{"".join(rows)}</tbody></table>
    <p id="empty" hidden>No matching areas. <button>Clear filters</button></p>
    <script>{_FILTER}</script>"""
        if rows
        else '<p class="empty">No flags waiting for review.</p>'
    )
    built = f"<p>Page built {esc(generated_at)}</p>" if static else ""
    body = f"""
    <div class="banner"><h1>Displacement monitor</h1>
    <p class="intro">Unusual changes in the number of internally displaced people in Nigeria.</p>
    {_survey_age(snapshot.latest_rounds, datetime.now(UTC).date())}
    <a href="#brief">AI IDP Monitor &darr;</a>
    {'<a href="demo/index.html">Watch the demo (3 minutes)</a>' if static else ""}
    </div>
    {_overview(pending, counts, {name: url(name) for name in all_states})}
    <div class="grid"><section id="queue">
    <div class="line heading"><h2>Review queue</h2>
    <span role="status">{len(rows)} pending</span></div>
    {table}</section>
    <aside><section id="rounds"><h2>Latest survey rounds</h2>
    {"".join(rounds) or "<p>No round reports are available yet.</p>"}</section>
    <section id="ranked"><h2>Pending by state</h2>
    <div class="ranked">{ranked or "<p>No pending reviews.</p>"}</div>
    <a href="#states">Browse all states ↓</a></section></aside></div>
    {_context(pending, snapshot.latest_rounds)}
    <section id="states"><h2>States and Federal Capital Territory</h2>
    <div class="directory">{states}</div></section>{built}
    <script>{_CHAT}</script>"""
    links = [
        ("health.json" if static else "/health", "Health (JSON)"),
        ("pending.json" if static else "/pending", "Pending reviews (JSON)"),
    ]
    return _shell("Displacement monitor", body, home, links, credit, overview=True)


def _render_state(payload: dict[str, Any], slug: str | None) -> str:
    esc = serve._esc
    state = str(payload["state"])
    home = "../index.html" if slug else "/"
    data = f"{slug}.json" if slug else "/drift-status/" + quote(state, safe="")
    cards = []
    for f in payload["flagged"]:
        status = str(f.get("review", audit.PENDING))
        decision = f.get("decision")
        note = ""
        if decision:
            note = f"<p>Decided {_date(str(decision['at'])[:10])}</p>"
        for n in f.get("notes", []):
            note += f"<p>Reviewer note added {_date(str(n['at'])[:10])}</p>"
        direction = "up" if (f.get("change") or 0) > 0 else "down"
        cards.append(f"""<article>
        <div class="line"><h3>{esc(f["area"])}</h3>
        <span class="badge" title="{esc(status)}">{esc(status.replace("_", " ").title())}</span>
        </div><p>Round {esc(f["round"])} · {_date(f.get("reporting_date"))}</p>
        <div class="stats">
        <span><b>{serve._fmt_int(f.get("prev_idps"))}</b> Previous</span>
        <span><b>{serve._fmt_int(f.get("idps"))}</b> Latest</span>
        <span><b class="{direction}">{serve._fmt_signed_int(f.get("change"))}</b> Change</span>
        <span><b>{serve._fmt_score(f.get("score"))}</b> Score</span></div>
        {note}<details><summary>Flag ID</summary><code>{esc(f.get("alert_id"))}</code></details>
        </article>""")
    latest_ids = {f.get("alert_id") for f in payload["flagged"]}
    earlier = "".join(
        f"<p>{esc(rec['area'])} · {_date(rec['reporting_date'])} · "
        f"{serve._fmt_signed_int(rec['change'])}</p><code>{esc(rec['alert_id'])}</code>"
        for rec in payload["audit_history"]
        if rec["status"] == audit.PENDING and rec["alert_id"] not in latest_ids
    )
    if earlier:
        earlier = f"<article><h3>Earlier flags awaiting review</h3>{earlier}</article>"
    quiet = "".join(
        f"<p>{esc(q.get('area'))} · {serve._fmt_int(q.get('last_idps'))} "
        f"in round {esc(q.get('last_round'))}</p>"
        for q in payload["went_quiet"]
    )
    causes = "".join(
        f"<p>{esc(q.get('area'))} · {esc(q.get('from'))} → {esc(q.get('to'))}</p>"
        for q in payload["cause_changed"]
    )
    body = f"""<a href="{home}">← Dashboard</a><h1>{esc(state)}</h1>
    <p class="intro">{esc(payload["pending_review"])} pending across all rounds</p>
    <div class="grid"><section><h2>Flagged areas in the latest reports</h2>
    {"".join(cards) or "<p>No flags listed for this state in the latest reports.</p>"}
    {earlier}</section>
    <aside><section><h2>Stopped reporting</h2>{quiet or "<p>None recorded.</p>"}</section>
    <section><h2>Main cause changed</h2>{causes or "<p>None recorded.</p>"}</section>
    </aside></div>"""
    return _shell(
        state,
        body,
        home,
        [
            (data, "State data (JSON)"),
            ("../pending.json" if slug else "/pending", "Pending reviews (JSON)"),
        ],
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
    images = out_dir / "images"
    images.mkdir(exist_ok=True)
    for photo in ("camp.jpg", "patrol.jpg", "quarters.jpg", "journalist.png"):
        shutil.copyfile(Path(__file__).with_name("images") / photo, images / photo)
    shutil.copytree(Path(__file__).with_name("demo"), out_dir / "demo", dirs_exist_ok=True)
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

    chat_keys = ("area", "state", "change", "prev_idps", "idps", "score", "reporting_date")
    _write_json(
        out_dir / "chat-context.json",
        {
            "rounds": snapshot.latest_rounds,
            "reports": available,
            "pending": [{key: row.get(key) for key in chat_keys} for row in pending],
            "news": news.load_news()[:3],
        },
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
        _render_index(snapshot, records, all_states, generated_at, credit),
        encoding="utf-8",
        newline="\n",
    )
    return {
        "out_dir": str(out_dir),
        "pending_reviews": len(pending),
        "reports": len(snapshot.reports),
        "state_pages": len(all_states),
    }
