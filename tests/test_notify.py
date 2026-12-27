"""Offline tests for the ntfy push notification helper (`dtm_sentinel.notify`)."""

import urllib.error
import urllib.request
from pathlib import Path

import pytest

from dtm_sentinel import audit, cli, notify


def test_notify_pending_skips_when_topic_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    calls: list[urllib.request.Request] = []
    log = tmp_path / "events.jsonl"
    audit.append(
        {"event": "opened", "alert_id": "a1", "area": "Yobe", "status": audit.PENDING},
        log,
    )
    sent = notify.notify_pending(log, sender=lambda req: (calls.append(req), 200)[1])
    assert sent is False
    assert calls == []


def test_notify_pending_skips_when_no_pending_flags(tmp_path: Path) -> None:
    calls: list[urllib.request.Request] = []
    log = tmp_path / "events.jsonl"
    audit.append(
        {"event": "opened", "alert_id": "a1", "area": "Yobe", "status": audit.PENDING},
        log,
    )
    audit.review("a1", audit.CONFIRMED, "ann", "checked", log)
    sent = notify.notify_pending(
        log, topic="my-topic", sender=lambda req: (calls.append(req), 200)[1]
    )
    assert sent is False
    assert calls == []


def test_notify_pending_posts_bounded_message_with_site_url(tmp_path: Path) -> None:
    calls: list[urllib.request.Request] = []
    log = tmp_path / "events.jsonl"
    for i in range(12):
        audit.append(
            {
                "event": "opened",
                "alert_id": f"series/r10/a2/NG{i:06d}",
                "area": f"Area {i} (Yobe)",
                "change": 1000 + i,
                "score": 3.2,
                "status": audit.PENDING,
            },
            log,
        )

    sent = notify.notify_pending(
        log,
        topic="dtm-alerts-test",
        server="https://ntfy.example",
        site_url="https://example.github.io/nigeria-idp-drift-monitor/",
        sender=lambda req: (calls.append(req), 200)[1],
    )
    assert sent is True
    assert len(calls) == 1
    req = calls[0]
    assert req.full_url == "https://ntfy.example/dtm-alerts-test"
    assert req.get_method() == "POST"
    assert req.headers["Title"] == "DTM Sentinel: 12 flag(s) waiting for review"
    assert isinstance(req.data, bytes)
    assert len(req.data) <= notify.MAX_BODY_BYTES
    body = req.data.decode("utf-8")
    assert "... and 2 more." in body
    assert "https://example.github.io/nigeria-idp-drift-monitor/" in body


def test_notify_failure_and_error_handling() -> None:
    calls: list[urllib.request.Request] = []
    assert (
        notify.notify_failure(
            "Pipeline failed",
            topic="dtm-alerts-test",
            run_url="https://github.com/org/repo/actions/runs/1",
            sender=lambda req: (calls.append(req), 200)[1],
        )
        is True
    )
    assert calls[0].headers["Priority"] == "high"
    assert b"actions/runs/1" in (calls[0].data or b"")

    def boom(_req: urllib.request.Request) -> int:
        raise urllib.error.URLError("offline")

    with pytest.raises(notify.NotifyError, match="offline"):
        notify.notify_failure("Pipeline failed", topic="dtm-alerts-test", sender=boom)


def test_cli_notify_exits_0_when_topic_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    log = tmp_path / "events.jsonl"
    log.write_text("", encoding="utf-8")
    assert cli.main(["notify", "--log", str(log)]) == 0
    assert cli.main(["notify", "--failure", "broken"]) == 0
