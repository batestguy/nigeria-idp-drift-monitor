"""Offline tests for the static status site generator (`dtm_sentinel.site`)."""

import json
from pathlib import Path
from typing import Any

from dtm_sentinel import audit, cli, site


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
    assert borno_json["flagged"][0]["decision"]["by"] == "officer-1"

    borno_html = (out / "states" / "borno.html").read_text(encoding="utf-8")
    assert "../index.html" in borno_html
    assert "CONFIRMED" in borno_html
    assert "matches field dispatch" in borno_html

    bauchi_json = json.loads((out / "states" / "bauchi.json").read_text(encoding="utf-8"))
    assert bauchi_json["status"] == "NO_FLAGS"
    assert (out / "states" / "bauchi.html").exists()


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
