"""Offline tests for the static status site generator (`dtm_sentinel.site`)."""

import json
from datetime import date
from pathlib import Path
from typing import Any

from dtm_sentinel import audit, cli, notify, site


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def test_build_site_emits_accessible_pages_relative_links_and_live_decisions(
    tmp_path: Path,
) -> None:
    reports = tmp_path / "reports"
    log = tmp_path / "audit" / "events.jsonl"
    state = tmp_path / "state" / "latest_round.json"
    lineage = tmp_path / "lineage.json"
    out = tmp_path / "_site"

    _write_json(
        reports / "series-a" / "round-010.json",
        {
            "operation": "Series A",
            "round": 10,
            "reporting_date": "2026-02-01",
            "model_version": "2",
            "checked_at": "2026-12-20T12:00:00Z",
            "areas": {"reported": 2, "flagged": 2},
            "flagged": [
                {
                    "admin_level": 2,
                    "admin_code": "NG008019",
                    "area": "Mafa (Borno)",
                    "alert_id": "series-a/r10/a2/NG008019",
                    "prev_round": 9,
                    "prev_idps": 10000,
                    "idps": 15000,
                    "change": 5000,
                    "score": 4.2,
                    "review": "PENDING_REVIEW",
                },
                {
                    "admin_level": 2,
                    "admin_code": "NG036003",
                    "area": "Damaturu <script>alert(1)</script> (Yobe)",
                    "alert_id": "series-a/r10/a2/NG036003",
                    "prev_round": 9,
                    "prev_idps": 2000,
                    "idps": 4000,
                    "change": 2000,
                    "score": 3.5,
                    "review": "PENDING_REVIEW",
                },
            ],
            "went_quiet": [],
            "cause_changed": [],
        },
    )
    audit.append(
        {
            "event": "opened",
            "alert_id": "series-a/r10/a2/NG008019",
            "area": "Mafa (Borno)",
            "at": "2026-12-20T12:00:00Z",
            "by": "dtm-sentinel",
            "change": 5000,
            "idps": 15000,
            "model_version": "2",
            "prev_idps": 10000,
            "prev_round": 9,
            "reporting_date": "2026-02-01",
            "score": 4.2,
            "status": audit.PENDING,
        },
        log,
    )
    audit.append(
        {
            "event": "opened",
            "alert_id": "series-a/r10/a2/NG036003",
            "area": "Damaturu <script>alert(1)</script> (Yobe)",
            "at": "2026-12-20T12:00:00Z",
            "by": "dtm-sentinel",
            "change": 2000,
            "idps": 4000,
            "model_version": "2",
            "prev_idps": 2000,
            "prev_round": 9,
            "reporting_date": "2026-02-01",
            "score": 3.5,
            "status": audit.PENDING,
        },
        log,
    )
    audit.review(
        "series-a/r10/a2/NG008019",
        audit.CONFIRMED,
        "officer-1",
        "matches field dispatch",
        log,
    )
    _write_json(state, {"Series A": {"round": 10, "reporting_date": "2026-02-01"}})
    _write_json(lineage, {"built_at": "2026-12-19T10:05:27Z", "git_commit": "abcdef123456"})

    summary = site.build_site(reports, log, state, lineage, out)
    assert summary["pending_reviews"] == 1
    assert summary["state_pages"] == 37

    assert (out / ".nojekyll").exists()
    health = json.loads((out / "health.json").read_text(encoding="utf-8"))
    assert health["status"] == "ok" and health["pending_reviews"] == 1
    assert health["lineage_commit"] == "abcdef1"

    pending = json.loads((out / "pending.json").read_text(encoding="utf-8"))
    assert pending["pending_count"] == 1

    index = (out / "index.html").read_text(encoding="utf-8")
    assert '<html lang="en">' in index
    assert 'class="skip-link"' in index
    assert '<main id="main">' in index
    assert "<h1>" in index
    assert "<caption>" in index
    assert '<th scope="col">' in index
    assert "states/yobe.html" in index
    assert "/drift-status/" not in index
    assert "Source: International Organization for Migration (IOM)" in index
    assert "<script>alert(1)</script>" not in index
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in index

    borno_json = json.loads((out / "states" / "borno.json").read_text(encoding="utf-8"))
    assert borno_json["status"] == "ALL_REVIEWED"
    assert borno_json["flagged"][0]["review"] == "CONFIRMED"
    assert set(borno_json["flagged"][0]["decision"]) == {"at"}

    borno_html = (out / "states" / "borno.html").read_text(encoding="utf-8")
    assert "../index.html" in borno_html
    assert "CONFIRMED" in borno_html
    assert "Decided" in borno_html

    bauchi_json = json.loads((out / "states" / "bauchi.json").read_text(encoding="utf-8"))
    assert bauchi_json["status"] == "NO_FLAGS"
    assert (out / "states" / "bauchi.html").exists()


def test_no_public_output_names_a_reviewer_or_gives_a_reason(tmp_path: Path, capsys: Any) -> None:
    """Invented names and notes, planted everywhere a careless edit could put them."""
    who, why = "Zainab Testperson", "secret-source-4711"
    log, private = tmp_path / "audit" / "events.jsonl", tmp_path / "private.jsonl"
    opened = {
        "event": "opened",
        "alert_id": "series-a/r10/a2/NG008019",
        "area": "Mafa (Borno)",
        "at": "2026-12-20T12:00:00Z",
        "change": 5000,
        "idps": 15000,
        "prev_idps": 10000,
        "score": 4.2,
        "status": audit.PENDING,
    }
    audit.append(opened, log)
    audit.append(opened | {"alert_id": "series-a/r10/a2/NG008020"}, log)
    for status in (None, audit.DISMISSED, None):
        audit.review("series-a/r10/a2/NG008019", status, who, why, log, private)
    audit.review("series-a/r10/a2/NG008020", None, who, why, log, private)
    assert who not in log.read_text("utf-8") and why not in log.read_text("utf-8")
    assert [e.get("by") for e in audit.history("series-a/r10/a2/NG008019", log, private)] == [
        None,
        *[who] * 3,
    ]
    # An older or hand-edited logbook and report must not get through either.
    with log.open("a", encoding="utf-8") as raw:
        raw.write(
            json.dumps(
                {
                    "event": "note",
                    "alert_id": "series-a/r10/a2/NG008020",
                    "at": "2026-12-21T12:00:00Z",
                    "by": who,
                    "reason": why,
                }
            )
            + "\n"
        )
    flag = opened | {"admin_level": 2, "reviewer": who, "comment": why}
    _write_json(
        tmp_path / "reports" / "series-a" / "round-010.json",
        {"operation": "Series A", "round": 10, "flagged": [flag], "went_quiet": [flag]},
    )
    out = tmp_path / "_site"
    site.build_site(
        tmp_path / "reports", log, tmp_path / "state.json", tmp_path / "lineage.json", out
    )
    pages = [p for p in out.rglob("*") if p.suffix in (".html", ".json")]
    assert len(pages) > 70
    for page in pages:
        text = page.read_text("utf-8")
        assert who not in text and why not in text, page

    sent: list[bytes] = []

    def sender(request: Any) -> int:
        sent.append(request.data)
        return 200

    notify.notify_pending(log, topic="t", sender=sender)
    assert sent and who.encode() not in sent[0] and why.encode() not in sent[0]


def test_the_page_opens_with_the_age_of_the_figures() -> None:
    rounds = {
        "Series <A>": {"round": 2, "reporting_date": "2026-03-31"},
        "Series B": {"round": 1, "reporting_date": "2026-12-20"},
        "Broken": {"round": 1},
    }
    text = site._survey_age(rounds, date(2027, 1, 1))
    assert "31 Mar 2026" in text and "(9 months ago)" in text and "(this month)" in text
    assert "&lt;A&gt;" in text and "Broken" not in text
    assert site._survey_age({}, date(2027, 1, 1)) == ""


def test_cli_site_builds_committed_public_records(tmp_path: Path) -> None:
    root = Path(__file__).parents[1]
    out = tmp_path / "site"
    code = cli.main(
        [
            "site",
            "--out-dir",
            str(out),
            "--reports-dir",
            str(root / "reports"),
            "--log",
            str(root / "audit" / "events.jsonl"),
            "--state",
            str(root / "state" / "latest_round.json"),
            "--lineage",
            str(root / "lineage.json"),
        ]
    )
    assert code == 0
    health = json.loads((out / "health.json").read_text(encoding="utf-8"))
    assert health["pending_reviews"] == 13
    assert (out / "states" / "yobe.html").exists()
    assert (out / "states" / "cross-river.json").exists()

    index = (out / "index.html").read_text(encoding="utf-8")
    assert index.count('class="level-') == 37
    assert 'aria-label="Yobe · 2 pending"' in index
    assert 'href="states/yobe.html"' in index
    assert "CC BY-SA 4.0" in index
    assert 'id="guide"' in index and 'id="news"' in index
    assert "How to interpret a score" in index
    assert "Summarize everything" not in index and "Reading the figures" not in index
    summary = index.split('id="brief"')[1].split("</section>")[0]
    assert "AI IDP Monitor" in summary and "<details" not in summary
    assert summary.count("<ul>") == 4 and "Round 52" in summary
    assert 'id="chat"' in index and "Amina" in index
    assert "Check the figures" not in index and "Read the headlines" not in index
    chat_data = (out / "chat-context.json").read_text(encoding="utf-8")
    assert len(json.loads(chat_data)["pending"]) == health["pending_reviews"]
    assert "review_command" not in chat_data and "notes" not in chat_data
    for photo in ("camp.jpg", "patrol.jpg", "quarters.jpg", "journalist.png"):
        assert (out / "images" / photo).is_file()
    assert 'href="demo/index.html"' in index
    demo = (out / "demo" / "index.html").read_text(encoding="utf-8")
    assert "Transcript" in demo and "Kevin MacLeod" in demo
    for name in ("demo.mp4", "poster.jpg"):
        assert name in demo and (out / "demo" / name).stat().st_size < 5_000_000
