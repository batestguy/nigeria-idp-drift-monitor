"""Render only verified observations, never free-form model output."""

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

PLAN = Path(__file__).with_name("brief.json")
TOPICS = {
    "relief supplies": r"\b(?:relief|aid|supplies|food)\b",
    "returning home": r"\b(?:returns?|returning|homecoming)\b",
    "resettlement": r"\b(?:resettl\w+|relocat\w+)\b",
    "rebuilding": r"\b(?:rebuild\w*|reconstruct\w*)\b",
    "flooding": r"\bflood\w*\b",
    "displacement camps": r"\bcamps?\b",
}
FOCUS = ("coverage", "timing", "direction")


def evidence(
    rows: list[dict[str, Any]], articles: list[dict[str, str]], rounds: dict[str, Any]
) -> dict[str, Any]:
    return {
        "rounds": rounds,
        "queue": [
            {k: r.get(k) for k in ("area", "state", "change", "reporting_date")} for r in rows
        ],
        "headlines": [a["title"] for a in articles[:3]],
    }


def fingerprint(data: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def checked(data: dict[str, Any], plan: Any) -> bool:
    if not isinstance(plan, dict) or plan.get("input") != fingerprint(data):
        return False
    topics = plan.get("topics")
    if plan.get("focus") not in FOCUS or not isinstance(topics, list):
        return False
    titles = data["headlines"]
    return len(topics) == len(titles) and all(
        isinstance(topic, str)
        and (topic == "other" or (topic in TOPICS and re.search(TOPICS[topic], title, re.I)))
        for title, topic in zip(titles, topics, strict=True)
    )


def _month(value: Any) -> str:
    try:
        return " in " + date.fromisoformat(str(value)).strftime("%B %Y")
    except ValueError:
        return ""


def interpret(data: dict[str, Any], path: Path = PLAN) -> tuple[bool, dict[str, list[str]]]:
    try:
        plan = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        plan = {}
    assisted = checked(data, plan)
    rows = data["queue"]
    changes = [r for r in rows if isinstance(r["change"], int)]
    up = [r for r in changes if r["change"] > 0]
    down = [r for r in changes if r["change"] < 0]
    if rows:
        count = len(rows)
        places = len({r["state"] for r in rows if r["state"]})
        intro = (
            f"{count} pending review{'s' if count != 1 else ''} across {places} "
            f"state{'s' if places != 1 else ''}."
        )
        if changes:
            intro += f" Reported counts rose in {len(up)} and fell in {len(down)}."
    else:
        intro = "No reviews are pending."
    parts = {"changes": [intro], "meaning": [], "news": []}
    for group, label in [(up, "increase"), (down, "decrease")]:
        if group:
            row = max(group, key=lambda r: abs(r["change"]))
            parts["changes"].append(
                f"The largest pending {label} was in {row['area']}, where the survey recorded "
                f"{abs(row['change']):,} {'more' if label == 'increase' else 'fewer'} people"
                f"{_month(row['reporting_date'])} than at the previous count for that area."
            )
    if rows:
        prompts = {
            "coverage": "Check survey coverage before interpreting a change as movement.",
            "timing": "Compare rounds within each area. Survey dates can differ by state.",
            "direction": "A lower count may reflect fewer people surveyed or people leaving.",
        }
        parts["meaning"].append(prompts[plan["focus"] if assisted else "coverage"])
    else:
        parts["meaning"].append("An empty queue does not rule out changes in unreported areas.")
    if data["headlines"]:
        topics = list(dict.fromkeys(t for t in plan["topics"] if t != "other")) if assisted else []
        if topics:
            names = ", ".join(topics[:-1]) + " and " + topics[-1] if len(topics) > 1 else topics[0]
            parts["news"].append(
                f"Headlines cover {names}. They cannot explain a survey change on their own."
            )
        else:
            parts["news"].append("Headlines alone cannot explain a survey change.")
    else:
        parts["news"].append("No recent headlines are available.")
    return assisted, parts
