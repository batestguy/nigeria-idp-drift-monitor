"""Refresh the site's Nigerian displacement headlines from public publisher feeds."""

import json
import re
import sys
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from html import unescape
from http.client import HTTPException, HTTPMessage
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import IO
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

NEWS_PATH = Path(__file__).with_name("news.json")
MAX_AGE_DAYS = 30
MAX_HEADLINES = 12
MAX_FEED_BYTES = 2 * 1024 * 1024

# Each publisher has its article domain and one or more public RSS endpoints.
PUBLISHERS = {
    "Channels Television": ("channelstv.com", ("https://www.channelstv.com/feed/",)),
    "Daily Trust": (
        "dailytrust.com",
        ("https://dailytrust.com/tag/idps/feed/", "https://dailytrust.com/feed/"),
    ),
    "Premium Times": (
        "premiumtimesng.com",
        (
            "https://www.premiumtimesng.com/tag/idp/feed",
            "https://www.premiumtimesng.com/tag/idps/feed",
            "https://www.premiumtimesng.com/feed",
        ),
    ),
    "Punch": ("punchng.com", ("https://rss.punchng.com/v1/category/latest_news",)),
    "Vanguard": (
        "vanguardngr.com",
        ("https://www.vanguardngr.com/tag/idps/feed/", "https://www.vanguardngr.com/feed/"),
    ),
}

_DISPLACEMENT = re.compile(
    r"\b(?:idps?|internally displaced|displaced (?:people|persons|residents|families|"
    r"communities|villagers|children|women|survivors)|displacement camps?)\b",
    re.IGNORECASE,
)
_NIGERIA = re.compile(
    r"\b(?:nigerians?|abia|abuja|adamawa|akwa ibom|anambra|bauchi|bayelsa|benue|borno|"
    r"cross river|delta state|ebonyi|edo|ekiti|enugu|gombe|imo state|jigawa|kaduna|kano|"
    r"katsina|kebbi|kogi|kwara|lagos|maiduguri|nasarawa|niger state|ogun|ondo|osun|"
    r"oyo|plateau|rivers state|sokoto|taraba|yobe|zamfara)\b",
    re.IGNORECASE,
)


def _trusted_url(url: str, hosts: set[str]) -> bool:
    if "\\" in url or any(char.isspace() or ord(char) < 32 for char in url):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and parts.netloc.lower() in hosts


class _FeedRedirect(HTTPRedirectHandler):
    def __init__(self, hosts: set[str]) -> None:
        self.hosts = hosts

    def redirect_request(
        self, req: Request, fp: IO[bytes], code: int, msg: str, headers: HTTPMessage, newurl: str
    ) -> Request | None:
        if not _trusted_url(newurl, self.hosts):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url: str, domain: str) -> bytes:
    hosts = {domain, f"www.{domain}", urlsplit(url).netloc}
    opener = build_opener(_FeedRedirect(hosts))
    request = Request(url, headers={"User-Agent": "DTM-Sentinel/1.0 (RSS reader)"})
    with opener.open(request, timeout=8) as response:
        data: bytes = response.read(MAX_FEED_BYTES + 1)
    if len(data) > MAX_FEED_BYTES:
        raise ValueError("RSS feed exceeds the size limit")
    return data


def _article(raw: object, today: date) -> dict[str, str] | None:
    if not isinstance(raw, dict):
        return None
    title, url, source, stamp = (raw.get(key) for key in ("title", "url", "source", "date"))
    if not isinstance(title, str) or not isinstance(url, str) or not isinstance(source, str):
        return None
    if not title.strip() or source not in PUBLISHERS or not isinstance(stamp, str):
        return None
    try:
        published = date.fromisoformat(stamp)
    except ValueError:
        return None
    if not 0 <= (today - published).days <= MAX_AGE_DAYS:
        return None
    domain, _ = PUBLISHERS[source]
    if not _trusted_url(url, {domain, f"www.{domain}"}):
        return None
    return {"title": title, "url": url.split("#", 1)[0], "source": source, "date": str(published)}


def _newest(articles: list[dict[str, str]]) -> list[dict[str, str]]:
    ordered = sorted(articles, key=lambda article: (article["date"], article["url"]), reverse=True)
    unique: dict[str, dict[str, str]] = {}
    for article in ordered:
        unique.setdefault(article["url"], article)
    return list(unique.values())[:MAX_HEADLINES]


def load_news(path: Path = NEWS_PATH, *, today: date | None = None) -> list[dict[str, str]]:
    """Read fresh headlines from a local snapshot without contacting publishers."""
    today = today or datetime.now(UTC).date()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    return _newest([article for row in raw if (article := _article(row, today)) is not None])


def _headlines(data: bytes, source: str, today: date) -> list[dict[str, str]]:
    channel = ElementTree.fromstring(data).find("channel")
    if channel is None:
        raise ValueError("Expected an RSS channel")
    articles = []
    for item in channel.findall("item"):
        title = " ".join(unescape(item.findtext("title", "")).split())
        if not _DISPLACEMENT.search(title):
            continue
        context = unescape(item.findtext("description", ""))
        if not _NIGERIA.search(f"{title} {context}"):
            continue
        try:
            published = parsedate_to_datetime(item.findtext("pubDate", "")).date()
        except (OverflowError, ValueError):
            continue
        article = _article(
            {
                "title": title,
                "url": item.findtext("link", "").strip(),
                "source": source,
                "date": str(published),
            },
            today,
        )
        if article is not None:
            articles.append(article)
    return articles


def refresh_news(path: Path = NEWS_PATH, *, today: date | None = None) -> list[dict[str, str]]:
    """Collect recent items while retaining fresh headlines from previous runs."""
    today = today or datetime.now(UTC).date()
    previous = load_news(path, today=today)
    collected = []
    for source, (domain, feeds) in PUBLISHERS.items():
        for url in feeds:
            try:
                collected.extend(_headlines(_fetch(url, domain), source, today))
            except (OSError, HTTPException, ValueError, ElementTree.ParseError) as exc:
                print(f"{source} feed unavailable ({url}): {exc}", file=sys.stderr)
    updated = _newest(collected + previous)
    if updated != previous:
        file = NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        )
        temporary = Path(file.name)
        try:
            with file:
                json.dump(updated, file, ensure_ascii=False, indent=2)
                file.write("\n")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    return updated


if __name__ == "__main__":
    print(f"{len(refresh_news())} recent displacement headlines available.")
