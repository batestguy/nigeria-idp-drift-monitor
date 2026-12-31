"""Exercise the news snapshot and refresh without using a live feed."""

import json
from datetime import date
from pathlib import Path
from urllib.error import URLError
from xml.sax.saxutils import escape

import pytest

from dtm_sentinel import news

TODAY = date(2026, 12, 31)
STORED = {
    "title": "Food reaches IDPs in Borno",
    "url": "https://dailytrust.com/borno-idps/",
    "source": "Daily Trust",
    "date": "2026-12-20",
}


def _item(title: str, url: str, stamp: str = "Wed, 30 Dec 2026 09:00:00 GMT") -> str:
    return (
        f"<item><title>{escape(title)}</title><link>{escape(url)}</link>"
        f"<pubDate>{stamp}</pubDate></item>"
    )


def test_snapshot_filters_invalid_and_expired_entries(tmp_path: Path) -> None:
    path = tmp_path / "news.json"
    rows = [
        STORED,
        {**STORED, "date": "2026-12-01", "url": "https://www.dailytrust.com/at-cutoff"},
        {**STORED, "date": "2026-11-30", "url": "https://dailytrust.com/too-old"},
        {**STORED, "date": "2027-01-01", "url": "https://dailytrust.com/future"},
        {**STORED, "date": "yesterday"},
        {**STORED, "url": "https://dailytrust.com.example.com/deceptive"},
        {**STORED, "url": "https://punchng.com/wrong-publisher"},
        {**STORED, "url": "https://dailytrust.com@example.com/deceptive"},
        {**STORED, "url": "https://dailytrust.com\\@example.com/deceptive"},
        {**STORED, "url": "http://dailytrust.com/plain-http"},
        {**STORED, "url": "javascript:alert(1)"},
        {**STORED, "url": STORED["url"] + "#comments"},
        {"title": "Missing fields"},
        None,
    ]
    path.write_text(json.dumps(rows), encoding="utf-8")
    assert news.load_news(path, today=TODAY) == rows[:2]


def test_snapshot_tolerates_missing_or_invalid_json(tmp_path: Path) -> None:
    path = tmp_path / "news.json"
    assert news.load_news(path, today=TODAY) == []
    path.write_text("[", encoding="utf-8")
    assert news.load_news(path, today=TODAY) == []


def test_refresh_merges_partial_results_and_filters_rss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "news.json"
    path.write_text(json.dumps([STORED]), encoding="utf-8")
    story = "https://www.premiumtimesng.com/plateau-idps/"
    headline = "Aid & supplies reach displaced people in Plateau"
    items = [
        _item(headline, story),
        _item(headline, story + "#comments"),
        _item("IDPs in Lagos receive supplies", "https://example.com/unsupported"),
        _item("IDPs in Sudan receive supplies", "https://www.premiumtimesng.com/sudan/"),
        _item("Lagos opens a market", "https://www.premiumtimesng.com/market/"),
        _item("IDPs in Lagos receive supplies", "https://www.premiumtimesng.com/undated", ""),
        _item("IDPs in Lagos receive supplies", "https://www.premiumtimesng.com/dated", "n/a"),
    ]
    rss = ("<rss><channel>" + "".join(items) + "</channel></rss>").encode()

    def fetch(url: str, domain: str) -> bytes:
        if domain == "dailytrust.com":
            raise URLError("publisher unavailable")
        if domain == "premiumtimesng.com":
            return rss
        return b"<html>Not an RSS feed</html>"

    monkeypatch.setattr(news, "_fetch", fetch)
    expected = [
        {"title": headline, "url": story, "source": "Premium Times", "date": "2026-12-30"},
        STORED,
    ]
    assert news.refresh_news(path, today=TODAY) == expected
    assert news.load_news(path, today=TODAY) == expected


def test_refresh_preserves_previous_file_on_feed_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "news.json"
    original = json.dumps([STORED], indent=4).encode()
    path.write_bytes(original)

    def fetch(url: str, domain: str) -> bytes:
        if domain == "dailytrust.com":
            raise URLError("publisher unavailable")
        return b"<rss><channel><item>truncated"

    monkeypatch.setattr(news, "_fetch", fetch)
    assert news.refresh_news(path, today=TODAY) == [STORED]
    assert path.read_bytes() == original
