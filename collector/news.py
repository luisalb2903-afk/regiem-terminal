"""News (RSS) und Wirtschaftskalender für die Startseite.

Es werden nur Schlagzeile, Quelle, Zeit und Link gespeichert – keine Artikeltexte.
Aufruf: python -m collector.news
"""
from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from html import unescape
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parents[1] / "web" / "data"

FEEDS = {
    "crypto": [
        ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
        ("Cointelegraph", "https://cointelegraph.com/rss"),
        ("The Block", "https://www.theblock.co/rss.xml"),
        ("Decrypt", "https://decrypt.co/feed"),
        ("Bitcoin Magazine", "https://bitcoinmagazine.com/.rss/full/"),
    ],
    "world": [
        ("ForexLive", "https://www.forexlive.com/feed/news"),
        ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_marketpulse"),
        ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
        ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
        ("Handelsblatt", "https://www.handelsblatt.com/contentexport/feed/top-themen"),
        ("tagesschau", "https://www.tagesschau.de/wirtschaft/index~rss2.xml"),
    ],
}
# Allgemeine Quellen nur mit Markt- oder Geopolitik-Bezug übernehmen (ForexLive ist komplett relevant)
UNFILTERED = {"ForexLive"}
RELEVANT = re.compile(
    r"\b(fed|fomc|ecb|ezb|boj|boe|pboc|central bank|notenbank|zins|rate|yield|anleihe|bond|inflation|cpi|pce|ppi|gdp|bip|jobs|payroll|"
    r"arbeitsmarkt|unemployment|recession|rezession|economy|economic|wirtschaft|konjunktur|market|markt|börse|stocks|aktien|dax|s&p|nasdaq|dow|"
    r"dollar|euro|yen|yuan|currency|währung|gold|oil|öl|opec|gas|energy|energie|tariff|zoll|zölle|trade|handel|sanction|sanktion|"
    r"war|krieg|attack|angriff|missile|rakete|drone|drohne|ceasefire|waffenruhe|military|militär|nato|ukraine|russia|russland|iran|israel|"
    r"gaza|china|taiwan|korea|red sea|rotes meer|hormuz|suez|shipping|schiff|tanker|strait|meerenge|sanctions|debt|schulden|default|"
    r"bank|crypto|krypto|bitcoin|etf|nvidia|ai trade|chip|semiconductor|halbleiter|trump|white house|congress|kongress|shutdown|election|wahl)\b",
    re.I)
CALENDAR = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
UA = {"User-Agent": "Mozilla/5.0 (RegimeTerminal; +https://github.com)"}


def _text(el, tag):
    x = el.find(tag)
    return unescape((x.text or "").strip()) if x is not None and x.text else ""


def _ts(s: str) -> int | None:
    if not s:
        return None
    try:
        return int(parsedate_to_datetime(s).timestamp())
    except (TypeError, ValueError):
        try:
            return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
        except ValueError:
            return None


def fetch_feed(source: str, url: str) -> list[dict]:
    try:
        r = requests.get(url, headers=UA, timeout=20)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception:
        return []
    items = []
    for it in root.iter("item"):
        title = re.sub(r"\s+", " ", _text(it, "title"))
        link = _text(it, "link")
        ts = _ts(_text(it, "pubDate")) or _ts(_text(it, "{http://purl.org/dc/elements/1.1/}date"))
        if title and link.startswith("https://") and ts:
            items.append({"title": title, "link": link, "src": source, "ts": ts})
    return items


def _key(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", title.lower())[:60]


def collect(max_age_h: int = 48, per_group: int = 14) -> dict:
    now = time.time()
    out = {"ts": int(now), "groups": {}}
    for group, feeds in FEEDS.items():
        seen, rows = set(), []
        for src, url in feeds:
            for it in fetch_feed(src, url):
                if group == "world" and src not in UNFILTERED and not RELEVANT.search(it["title"]):
                    continue
                k = _key(it["title"])
                if k in seen or now - it["ts"] > max_age_h * 3600 or it["ts"] > now + 600:
                    continue
                seen.add(k)
                rows.append(it)
        rows.sort(key=lambda x: -x["ts"])
        # nicht mehr als 4 Meldungen je Quelle, damit der Feed gemischt bleibt
        per_src, picked = {}, []
        for it in rows:
            if per_src.get(it["src"], 0) >= 4:
                continue
            per_src[it["src"]] = per_src.get(it["src"], 0) + 1
            picked.append(it)
            if len(picked) >= per_group:
                break
        out["groups"][group] = picked
    return out


def calendar() -> dict:
    try:
        r = requests.get(CALENDAR, headers=UA, timeout=20)
        r.raise_for_status()
        rows = r.json()
    except Exception:
        return {"ts": int(time.time()), "events": []}
    ev = []
    for e in rows:
        if e.get("impact") not in ("High", "Medium"):
            continue
        if e.get("country") not in ("USD", "EUR", "CNY", "JPY", "GBP"):
            continue
        ts = _ts(e.get("date", ""))
        if not ts:
            continue
        ev.append({"ts": ts, "title": e.get("title", ""), "cc": e.get("country"), "impact": e.get("impact"),
                   "forecast": e.get("forecast") or "", "previous": e.get("previous") or ""})
    ev.sort(key=lambda x: x["ts"])
    return {"ts": int(time.time()), "events": ev}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    news = collect()
    cal = calendar()
    (OUT / "news.json").write_text(json.dumps(news, ensure_ascii=False, separators=(",", ":")))
    (OUT / "calendar.json").write_text(json.dumps(cal, ensure_ascii=False, separators=(",", ":")))
    print("News:", {g: len(v) for g, v in news["groups"].items()}, "Termine:", len(cal["events"]))


if __name__ == "__main__":
    main()
