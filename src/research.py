"""Best-effort trend discovery using public Google Trends and Google News RSS."""
from __future__ import annotations

import html
import re
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import requests

TRENDS_URL = "https://trends.google.com/trending/rss"
NEWS_URL = "https://news.google.com/rss/search"
HEADERS = {
    "User-Agent": "DailySocialManager/2.0 (+https://github.com/david63700/daily-social-manager)"
}
# Avoid automatically choosing distressing or violent breaking-news topics.
EXCLUDED_TERMS = (
    "suicide", "self-harm", "shooting", "bomb", "terror attack", "massacre",
    "murder", "rape", "porn", "weapon", "gunman", "school attack",
)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child(node: ET.Element, name: str) -> ET.Element | None:
    return next((item for item in list(node) if _local_name(item.tag) == name.lower()), None)


def _clean(node: ET.Element | None) -> str:
    if node is None:
        return ""
    value = html.unescape("".join(node.itertext()))
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def parse_rss(xml_text: str) -> list[dict[str, str]]:
    """Parse RSS items, including namespaced source elements."""
    root = ET.fromstring(xml_text)
    records: list[dict[str, str]] = []
    for node in root.iter():
        if _local_name(node.tag) != "item":
            continue
        source = _child(node, "source")
        records.append({
            "title": _clean(_child(node, "title")),
            "description": _clean(_child(node, "description"))[:700],
            "url": _clean(_child(node, "link")),
            "published": _clean(_child(node, "pubDate")),
            "publisher": _clean(source),
            "publisher_url": source.attrib.get("url", "") if source is not None else "",
        })
    return [item for item in records if item["title"] and item["url"]]


def publisher_key(item: dict[str, str]) -> str:
    candidate = item.get("publisher_url") or item.get("url") or ""
    host = urlparse(candidate).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if host and host != "news.google.com":
        return host
    return item.get("publisher", "").strip().casefold()


def _traffic_score(raw: str) -> int:
    match = re.search(r"([\d.]+)\s*([KM]?)", raw.upper().replace(",", "").replace("+", ""))
    if not match:
        return 0
    return int(float(match.group(1)) * {"K": 1_000, "M": 1_000_000}.get(match.group(2), 1))


def _traffic_for_item(item: ET.Element) -> str:
    for child in item.iter():
        if _local_name(child.tag) == "approx_traffic":
            return _clean(child)
    return ""


def fetch_news(query: str, country: str = "IN", timeout: int = 15) -> list[dict[str, str]]:
    response = requests.get(
        NEWS_URL,
        params={"q": query, "hl": "en-IN", "gl": country, "ceid": f"{country}:en"},
        headers=HEADERS,
        timeout=timeout,
    )
    response.raise_for_status()
    unique: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in parse_rss(response.text):
        key = publisher_key(item)
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(item)
        if len(unique) >= 4:
            break
    return unique


def collect_trends(country: str = "IN", max_items: int = 8) -> list[dict]:
    """Return trends with at least two distinct news publishers.

    This discovers search interest and source links; it does not certify the truth
    of headlines or replace checking the source articles.
    """
    try:
        response = requests.get(
            TRENDS_URL, params={"geo": country}, headers=HEADERS, timeout=15
        )
        response.raise_for_status()
        root = ET.fromstring(response.text)
    except (requests.RequestException, ET.ParseError, ValueError) as exc:
        print(f"Google Trends RSS unavailable; use evergreen topics: {exc}")
        return []

    rss_items = [node for node in root.iter() if _local_name(node.tag) == "item"]
    results: list[dict] = []
    seen: set[str] = set()
    for node in rss_items[:20]:
        title = _clean(_child(node, "title"))
        key = re.sub(r"\W+", " ", title.casefold()).strip()
        if not key or key in seen or any(term in key for term in EXCLUDED_TERMS):
            continue
        seen.add(key)
        try:
            sources = fetch_news(title, country=country)
        except (requests.RequestException, ET.ParseError, ValueError) as exc:
            print(f"News RSS unavailable for {title!r}: {exc}")
            continue
        publishers = {publisher_key(source) for source in sources}
        publishers.discard("")
        if len(publishers) < 2:
            continue
        traffic = _traffic_for_item(node)
        results.append({
            "query": title,
            "traffic": traffic,
            "traffic_score": _traffic_score(traffic),
            "trend_published": _clean(_child(node, "pubDate")),
            "sources": sources,
            "research_source": "Google Trends RSS + Google News RSS",
        })
        if len(results) >= max_items:
            break

    results.sort(key=lambda row: row.get("traffic_score", 0), reverse=True)
    return results
