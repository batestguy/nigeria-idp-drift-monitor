"""The review logbook: an append-only file of events, one JSON object per line.

Lines are only ever added. A flag's state is worked out by reading its events in order:
`opened` sets PENDING_REVIEW, `decided` sets CONFIRMED or DISMISSED, `note` changes nothing.
A decision is final: to correct one, add a note saying why, so the record shows both.
"""

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PENDING, CONFIRMED, DISMISSED = "PENDING_REVIEW", "CONFIRMED", "DISMISSED"
LOG = Path("audit/events.jsonl")


class AuditError(ValueError):
    """The event was refused; the logbook is unchanged."""


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def read(path: Path = LOG) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    events = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise AuditError(f"{path} line {number} is not valid; repair it by hand") from exc
    return events


def append(event: dict[str, Any], path: Path = LOG) -> None:
    """Add one whole line. Refuses if the file does not end cleanly, e.g. after a crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    with path.open("ab") as log:
        if log.tell():
            with path.open("rb") as check:
                check.seek(-1, 2)
                if check.read(1) != b"\n":
                    raise AuditError(f"{path} does not end with a whole line; repair it by hand")
        log.write(line)


def states(events: list[dict[str, Any]]) -> dict[str, str]:
    """Each flag's current state, in the order the flags were opened."""
    found: dict[str, str] = {}
    for event in events:
        if event["event"] == "opened":
            found[event["alert_id"]] = PENDING
        elif event["event"] == "decided":
            found[event["alert_id"]] = event["status"]
    return found


def opened(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {e["alert_id"]: e for e in events if e["event"] == "opened"}


def review(alert_id: str, status: str | None, reviewer: str, reason: str, path: Path = LOG) -> str:
    """Record a decision (status CONFIRMED or DISMISSED) or, with status None, a note."""
    reviewer, reason = reviewer.strip(), reason.strip()
    if not reviewer or not reason:
        raise AuditError("a reviewer ID and a reason are both required")
    current = states(read(path)).get(alert_id)
    if current is None:
        raise AuditError(f"no flag called {alert_id!r}; `dtm-sentinel pending` lists them")
    if status is not None and status not in (CONFIRMED, DISMISSED):
        raise AuditError(f"unknown decision {status!r}")
    if status is not None and current != PENDING:
        raise AuditError(
            f"{alert_id} was already {current}; decisions are final, add a note instead"
        )
    event = {"event": "note" if status is None else "decided", "alert_id": alert_id}
    if status is not None:
        event["status"] = status
    append(event | {"at": now(), "by": reviewer, "reason": reason}, path)
    return status or current


def commit(alert_id: str, status: str, path: Path = LOG) -> str | None:
    """Commit only the logbook. Returns why it failed, or None if it worked."""
    for command in (
        ["git", "add", "--", str(path)],
        ["git", "commit", "-m", f"Review {alert_id}: {status}", "--", str(path)],
    ):
        try:
            done = subprocess.run(command, capture_output=True, text=True)
        except OSError as exc:
            return str(exc)
        if done.returncode:
            return (done.stderr or done.stdout).strip()
    return None
