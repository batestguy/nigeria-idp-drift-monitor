"""Offline tests for the read-only FastAPI web service (`dtm_sentinel.serve`)."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dtm_sentinel import audit, serve


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


@pytest.fixture
def public_dir(tmp_path: Path) -> dict[str, Path]:
    reports = tmp_path / "reports"
    log = tmp_path / "audit" / "events.jsonl"
    state = tmp_path / "state" / "latest_round.json"
    lineage = tmp_path / "lineage.json"

    # Older round (should be ignored in favour of round-010.json)
    _write_json(
        reports / "series-a" / "round-009.json",
        {
            "operation": "Series A",
            "round": 9,
            "reporting_date": "2025-12-01",
            "model_version": "1",
            "checked_at": "2026-12-01T10:00:00Z",
            "areas": {"reported": 2, "flagged": 1},
            "flagged": [
                {
                    "admin_level": 2,
                    "admin_code": "NG008001",
                    "area": "OldTown (Borno)",
                    "alert_id": "series-a/r9/a2/NG008001",
                    "score": 3.0,
                    "review": "PENDING_REVIEW",
                }
            ],
            "went_quiet": [],
            "cause_changed": [],
        },
    )

    _write_json(
        reports / "series-a" / "round-010.json",
        {
            "operation": "Series A",
            "round": 10,
            "reporting_date": "2026-02-01",
            "model_version": "2",
            "checked_at": "2026-12-20T12:00:00Z",
            "areas": {"reported": 4, "flagged": 2},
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
                    "percent_change": 50.0,
                    "score": 4.2,
                    "review": "PENDING_REVIEW",
                },
                {
                    "admin_level": 2,
                    "admin_code": "NG099001",
                    "area": "TestTown <script>alert(1)</script> (Northland)",
                    "alert_id": "series-a/r10/a2/NG099001",
                    "prev_round": 9,
                    "prev_idps": 2000,
                    "idps": 4000,
                    "change": 2000,
                    "percent_change": 100.0,
                    "score": 3.5,
                    "review": "PENDING_REVIEW",
                },
            ],
            "went_quiet": [
                {
                    "admin_level": 2,
                    "admin_code": "NG009001",
                    "area": "QuietLga (Cross River)",
                    "last_round": 9,
                    "last_idps": 120,
                }
            ],
            "cause_changed": [
                {
                    "admin_level": 1,
                    "admin_code": "NG015",
                    "area": "FCT",
                    "from": "Natural disaster",
                    "to": "Conflict and insecurity",
                }
            ],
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
            "alert_id": "series-a/r10/a2/NG099001",
            "area": "TestTown <script>alert(1)</script> (Northland)",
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

    _write_json(state, {"Series A": {"round": 10, "reporting_date": "2026-02-01"}})
    _write_json(
        lineage,
        {
            "built_at": "2026-12-19T10:05:27Z",
            "git_commit": "1234567890abcdef",
        },
    )
    return {"reports": reports, "log": log, "state": state, "lineage": lineage}


def _client(paths: dict[str, Path]) -> TestClient:
    app = serve.create_app(
        reports_dir=paths["reports"],
        log_path=paths["log"],
        state_path=paths["state"],
        lineage_path=paths["lineage"],
    )
    return TestClient(app)


def test_health_returns_ok_with_latest_round_and_pending_count(public_dir: dict[str, Path]) -> None:
    resp = _client(public_dir).get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["pending_reviews"] == 2
    assert body["latest_rounds"]["Series A"]["round"] == 10
    assert [r["round"] for r in body["reports_available"]] == [10]
    assert body["lineage_built_at"] == "2026-12-19T10:05:27Z"
    assert body["lineage_commit"] == "1234567"


def test_health_returns_503_when_audit_log_is_corrupt(public_dir: dict[str, Path]) -> None:
    public_dir["log"].write_text("{not valid json\n", encoding="utf-8")
    resp = _client(public_dir).get("/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert "error" in body


def test_drift_status_matches_case_hyphens_aliases_and_synthetic_states(
    public_dir: dict[str, Path],
) -> None:
    client = _client(public_dir)

    borno = client.get("/drift-status/borno")
    assert borno.status_code == 200
    assert borno.json()["state"] == "Borno"
    assert borno.json()["status"] == "PENDING_REVIEW"
    assert borno.json()["pending_review"] == 1
    assert borno.json()["flagged"][0]["area"] == "Mafa (Borno)"

    cross_river = client.get("/drift-status/Cross-River")
    assert cross_river.status_code == 200
    assert cross_river.json()["state"] == "Cross River"
    assert cross_river.json()["status"] == "NO_FLAGS"
    assert len(cross_river.json()["went_quiet"]) == 1

    fct = client.get("/drift-status/abuja")
    assert fct.status_code == 200
    assert fct.json()["state"] == "FCT"
    assert len(fct.json()["cause_changed"]) == 1

    bauchi = client.get("/drift-status/Bauchi")
    assert bauchi.status_code == 200
    assert bauchi.json()["status"] == "NO_FLAGS"
    assert bauchi.json()["flagged"] == []

    synthetic = client.get("/drift-status/Northland")
    assert synthetic.status_code == 200
    assert synthetic.json()["state"] == "Northland"
    assert synthetic.json()["pending_review"] == 1

    missing = client.get("/drift-status/Atlantis")
    assert missing.status_code == 404


def test_drift_status_reflects_live_audit_decision_and_note(public_dir: dict[str, Path]) -> None:
    client = _client(public_dir)
    # Report JSON still says PENDING_REVIEW, but we append a decision + note to audit log.
    audit.review(
        "series-a/r10/a2/NG008019",
        audit.CONFIRMED,
        "officer-1",
        "matches field dispatch",
        public_dir["log"],
    )
    audit.review(
        "series-a/r10/a2/NG008019",
        None,
        "officer-2",
        "confirmed with state team",
        public_dir["log"],
    )

    resp = client.get("/drift-status/Borno")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ALL_REVIEWED"
    assert body["pending_review"] == 0
    flag = body["flagged"][0]
    assert flag["review"] == "CONFIRMED"
    assert set(flag["decision"]) == {"at"} and set(flag["notes"][0]) == {"at"}
    for path in ("/", "/health", "/pending", "/drift-status/Borno", "/states/Borno"):
        text = client.get(path).text
        for secret in ("officer-1", "officer-2", "field dispatch", "state team"):
            assert secret not in text, path


def test_pending_lists_filters_and_updates_after_review(public_dir: dict[str, Path]) -> None:
    client = _client(public_dir)

    all_pending = client.get("/pending")
    assert all_pending.status_code == 200
    assert all_pending.json()["pending_count"] == 2
    assert "dtm-sentinel review" in all_pending.json()["items"][0]["review_command"]

    borno_only = client.get("/pending", params={"state": "borno"})
    assert borno_only.status_code == 200
    assert borno_only.json()["pending_count"] == 1
    assert borno_only.json()["items"][0]["state"] == "Borno"

    assert client.get("/pending", params={"state": "Atlantis"}).status_code == 404

    audit.review(
        "series-a/r10/a2/NG008019",
        audit.DISMISSED,
        "reviewer-1",
        "site list changed",
        public_dir["log"],
    )
    after = client.get("/pending")
    assert after.json()["pending_count"] == 1
    assert after.json()["items"][0]["state"] == "Northland"


def test_index_html_is_accessible_and_escapes_dynamic_values(public_dir: dict[str, Path]) -> None:
    resp = _client(public_dir).get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    text = resp.text
    assert '<html lang="en">' in text
    assert 'class="skip-link"' in text
    assert '<main id="main">' in text
    assert "<h1>" in text
    assert "<caption>" in text
    assert '<th scope="col">' in text
    assert "Source: International Organization for Migration (IOM)" in text
    assert "PENDING_REVIEW" in text
    # Dynamic text must be HTML-escaped, never injected as raw script tags.
    assert "<script>alert(1)</script>" not in text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in text


def test_state_html_links_and_errors(public_dir: dict[str, Path]) -> None:
    client = _client(public_dir)
    assert 'href="/states/Borno"' in client.get("/").text
    page = client.get("/states/borno")
    assert page.status_code == 200
    assert "Mafa" in page.text and 'href="/drift-status/Borno"' in page.text
    assert "OldTown" not in page.text
    assert "&lt;script&gt;" in client.get("/states/Northland").text
    assert client.get("/states/unknown").status_code == 404
    assert "No flags listed" in client.get("/states/Bauchi").text
    public_dir["log"].write_text("{bad json", encoding="utf-8")
    for path in ("/", "/states/Borno"):
        response = client.get(path)
        assert response.status_code == 503
        assert "temporarily unavailable" in response.text


def test_committed_public_records_smoke() -> None:
    root = Path(__file__).parents[1]
    app = serve.create_app(
        reports_dir=root / "reports",
        log_path=root / "audit" / "events.jsonl",
        state_path=root / "state" / "latest_round.json",
        lineage_path=root / "lineage.json",
    )
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["pending_reviews"] == 13

    yobe = client.get("/drift-status/Yobe")
    assert yobe.status_code == 200
    assert yobe.json()["pending_review"] == 2
