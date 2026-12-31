import json
from pathlib import Path

from dtm_sentinel import brief


def test_checked_summary_uses_only_supported_topics_and_exact_changes(tmp_path: Path) -> None:
    data = brief.evidence(
        [
            {"area": "A", "state": "Yobe", "change": 1400, "reporting_date": "2026-03-31"},
            {"area": "B", "state": "Yobe", "change": -52, "reporting_date": "2026-02-28"},
        ],
        [{"title": "Relief materials reach displaced families"}],
    )
    path = tmp_path / "brief.json"
    plan = {"input": brief.fingerprint(data), "focus": "timing", "topics": ["relief supplies"]}
    path.write_text(json.dumps(plan))
    assisted, lines = brief.interpret(data, path)
    assert assisted and "relief supplies" in lines[-1]
    assert "1,400 more" in lines[1] and "52 fewer" in lines[2]
    assert "February 2026" in lines[2]
    assert not brief.checked(data, {**plan, "topics": ["flooding"]})
    assert not brief.checked(data, {**plan, "focus": "<script>"})
    data["queue"][0]["change"] = 1300
    assisted, lines = brief.interpret(data, path)
    assert not assisted and "1,300 more" in lines[1]


def test_missing_or_broken_plan_still_gives_an_empty_summary(tmp_path: Path) -> None:
    path = tmp_path / "brief.json"
    for raw in ("", "{", "null", "[]"):
        path.write_text(raw)
        assisted, lines = brief.interpret(brief.evidence([], []), path)
        assert not assisted and "No reviews" in lines[0]
