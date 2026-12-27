"""Send push notifications via ntfy when alerts await review or a scheduled check fails."""

import os
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

from dtm_sentinel import audit

DEFAULT_SERVER = "https://ntfy.sh"
MAX_BODY_BYTES = 4096  # Free hosted ntfy limit per message (docs.ntfy.sh).

Sender = Callable[[urllib.request.Request], int]


class NotifyError(RuntimeError):
    """The notification could not be delivered."""


def _default_sender(req: urllib.request.Request) -> int:
    with urllib.request.urlopen(req, timeout=15) as resp:
        return int(resp.status)


def _trim_utf8(text: str, limit: int = MAX_BODY_BYTES) -> bytes:
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return raw
    return raw[: limit - 3].decode("utf-8", errors="ignore").encode("utf-8") + b"..."


def _send(
    *,
    topic: str,
    server: str,
    title: str,
    body: str,
    priority: str,
    tags: str,
    sender: Sender | None,
) -> None:
    url = f"{server.rstrip('/')}/{quote(topic, safe='')}"
    req = urllib.request.Request(
        url,
        data=_trim_utf8(body),
        headers={
            "Title": title,
            "Priority": priority,
            "Tags": tags,
            "Content-Type": "text/plain; charset=utf-8",
        },
        method="POST",
    )
    deliver = sender or _default_sender
    try:
        status = deliver(req)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise NotifyError(f"ntfy notification failed: {exc}") from exc
    if status < 200 or status >= 300:
        raise NotifyError(f"ntfy returned HTTP {status}")


def notify_pending(
    log_path: Path = audit.LOG,
    *,
    topic: str | None = None,
    server: str | None = None,
    site_url: str | None = None,
    sender: Sender | None = None,
) -> bool:
    """Notify reviewers if any flags are PENDING_REVIEW. Returns True when a message was sent."""
    chosen_topic = (topic if topic is not None else os.environ.get("NTFY_TOPIC", "")).strip()
    if not chosen_topic:
        print("NTFY_TOPIC is not set; skipping notification.")
        return False

    events = audit.read(log_path)
    details = audit.opened(events)
    waiting = [key for key, state in audit.states(events).items() if state == audit.PENDING]
    if not waiting:
        print("No pending flags; skipping notification.")
        return False

    lines = [f"{len(waiting)} displacement flag(s) are waiting for human review:"]
    for key in waiting[:10]:
        d = details.get(key, {})
        area = d.get("area", key)
        change = d.get("change")
        score = d.get("score")
        if isinstance(change, (int, float)) and isinstance(score, (int, float)):
            lines.append(f"- {area}: {int(change):+,} (score {float(score):+.1f})")
        else:
            lines.append(f"- {area}")
    if len(waiting) > 10:
        lines.append(f"... and {len(waiting) - 10} more.")
    if site_url:
        lines.append(f"Status page: {site_url}")
    lines.append("Review via: uv run dtm-sentinel review <FLAG_ID> --confirm|--dismiss ...")

    _send(
        topic=chosen_topic,
        server=(server or os.environ.get("NTFY_SERVER") or DEFAULT_SERVER),
        title=f"DTM Sentinel: {len(waiting)} flag(s) waiting for review",
        body="\n".join(lines),
        priority="default",
        tags="warning",
        sender=sender,
    )
    print(f"Sent ntfy alert for {len(waiting)} pending flag(s).")
    return True


def notify_failure(
    message: str,
    *,
    topic: str | None = None,
    server: str | None = None,
    run_url: str | None = None,
    sender: Sender | None = None,
) -> bool:
    """Send a failure alert when an automated check stops with an error."""
    chosen_topic = (topic if topic is not None else os.environ.get("NTFY_TOPIC", "")).strip()
    if not chosen_topic:
        print("NTFY_TOPIC is not set; skipping failure notification.")
        return False

    lines = [message.strip()]
    resolved_run = (run_url if run_url is not None else os.environ.get("DTM_RUN_URL", "")).strip()
    if resolved_run:
        lines.append(f"Run log: {resolved_run}")

    _send(
        topic=chosen_topic,
        server=(server or os.environ.get("NTFY_SERVER") or DEFAULT_SERVER),
        title="DTM Sentinel: automated check failed",
        body="\n".join(lines),
        priority="high",
        tags="rotating_light",
        sender=sender,
    )
    print("Sent ntfy failure alert.")
    return True
