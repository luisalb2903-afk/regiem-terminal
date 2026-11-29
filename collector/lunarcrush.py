"""Social-Daten über LunarCrush: Sentiment, Galaxy Score und Social-Volumen je Coin sowie die meistgelesenen X-Posts.

Braucht LUNARCRUSH_API_KEY. Pro Lauf etwa 7 Abrufe (Tageslimit laut Plan rund 3.000).
Aufruf: python -m collector.lunarcrush
"""
from __future__ import annotations

import json
import os
import re
import time

import requests

from config import OUT, RAW
from collector.status import mark

BASE = "https://lunarcrush.com/api4/public"
TOPICS = ("bitcoin", "ethereum", "hyperliquid", "solana", "crypto", "federal reserve")
# Nachrichten- und Daten-Accounts, die schnell und meist sachlich melden: bekommen Vorrang
NEWS_ACCOUNTS = {"watcherguru", "deitaone", "tier10k", "wublockchain", "lookonchain", "spotonchain", "whale_alert", "unusual_whales",
                 "kobeissiletter", "zerohedge", "firstsquawk", "livesquawk", "financialjuice", "coindesk", "cointelegraph", "theblock__",
                 "bitcoinmagazine", "glassnode", "cryptoquant_com", "santimentfeed", "ai_9684xtpa", "embercn", "hyperliquidx", "solidintel_x",
                 "decryptmedia", "blockworks_", "bloomberg", "reuters", "cnbc", "wsj", "markets", "thestalwart", "nickgerli1", "vaneck_us"}
# Werbung, Plattform-Accounts und Spam
PROMO = re.compile(r"\b(trade on|sign ?up|download|use (my )?code|giveaway|airdrop|0% fees?|no fees|now available|available in|join (us|now)|link in bio|"
                   r"referral|promo|bonus|presale|whitelist|mint now|claim (your|now)|register|deposit|cashback|earn up to|apy|free \$|win \$)\b", re.I)
BRANDS = re.compile(r"kalshi|polymarket|metamask|bybit|binance|okx|coinbase|kraken|bitget|mexc|kucoin|gate\.?io|htx|bingx|phantom|trust ?wallet|"
                    r"ledger|trezor|monica|crypto\.com|robinhood|etoro|bitpanda|blofin|weex|lbank|toobit|bitunix", re.I)
CRYPTO = re.compile(r"bitcoin|\bbtc\b|ethereum|\beth\b|crypto|solana|\bsol\b|hyperliquid|\bhype\b|stablecoin|altcoin|\betfs?\b|liquidat|whale|"
                    r"funding|open interest|on-?chain|defi|miner|mining|halving|\$[a-z]{2,6}\b", re.I)
CLICKBAIT = re.compile(r"this guy|made \+?\$\d|millionaire|passive income|democrat|republican|\bmaga\b|woke|liberal|morons|leftist|"
                       r"fuck|shit|dm me|telegram|whatsapp|follow (me|for)|retweet|like and|not financial advice|nfa\b|100x|1000x|gem\b", re.I)
RELEVANT = re.compile(r"bitcoin|btc|ethereum|\beth\b|crypto|krypto|solana|\bsol\b|hyperliquid|\bhype\b|\betf|\bfed\b|fomc|powell|\bcpi\b|inflation|"
                      r"rate (cut|hike)|tariff|treasury|stablecoin|liquidat|whale|altcoin|\$[a-z]{2,6}\b|market|price|rally|crash|bull|bear|"
                      r"blackrock|saylor|strategy|sec\b|regulat|reserve|oil|iran|china|recession|yield|dollar", re.I)


def lc_symbol(coin: str) -> str:
    return coin[1:] if coin.startswith("k") and coin[1:].isupper() else coin


def history(s: requests.Session, coins: list[str]) -> int:
    """Tägliche Social-Historie je Coin (Stimmung, Galaxy Score, Interaktionen) für das Sentiment-Modell.
    Erstmals komplett (seit 2020), danach einmal am Tag die letzte Woche."""
    d = RAW / "lunarcrush" / "ts"
    d.mkdir(parents=True, exist_ok=True)
    today = int(time.time() // 86400 * 86400)
    n = 0
    for c in coins:
        p = d / f"{c}.json"
        old = json.loads(p.read_text()) if p.exists() else []
        if old and old[-1]["t"] >= today - 86400:
            continue  # gestriger Tag ist schon da
        try:
            r = s.get(f"{BASE}/coins/{lc_symbol(c)}/time-series/v2", params={"bucket": "day", "interval": "1w" if old else "all"}, timeout=60)
            rows = r.json().get("data") or [] if r.status_code == 200 else []
        except (requests.RequestException, ValueError):
            continue
        new = {int(x["time"]) // 86400 * 86400: {"t": int(x["time"]) // 86400 * 86400, "sent": x.get("sentiment"), "gs": x.get("galaxy_score"),
                                                "inter": x.get("interactions"), "posts": x.get("posts_active"), "dom": x.get("social_dominance"),
                                                "close": x.get("close")}
               for x in rows if x.get("time")}
        if not new:
            continue
        m = {r["t"]: r for r in old}
        m.update(new)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps([m[k] for k in sorted(m)], separators=(",", ":")))
        tmp.replace(p)
        n += 1
        time.sleep(0.2)
    return n


def main() -> None:
    key = os.environ.get("LUNARCRUSH_API_KEY")
    if not key:
        mark("lunarcrush", False, "kein LUNARCRUSH_API_KEY")
        return
    s = requests.Session()
    s.headers["Authorization"] = "Bearer " + key
    t0 = time.time()
    try:
        coins = json.loads((RAW / "universe.json").read_text())
        rows = s.get(f"{BASE}/coins/list/v2", params={"limit": 1000, "sort": "market_cap"}, timeout=60).json()["data"]
        by_sym = {}
        for r in rows:  # bei doppelten Symbolen gewinnt die höhere Marktkapitalisierung (Liste ist danach sortiert)
            by_sym.setdefault(str(r.get("symbol", "")).upper(), r)
        social = {}
        for c in coins:
            r = by_sym.get(lc_symbol(c).upper())
            if not r:
                continue
            social[c] = {k: r.get(k) for k in ("galaxy_score", "galaxy_score_previous", "alt_rank", "alt_rank_previous", "sentiment",
                                               "social_volume_24h", "interactions_24h", "social_dominance")}
        # Verlauf für spätere Modelle mitschreiben
        hist = RAW / "lunarcrush"
        hist.mkdir(parents=True, exist_ok=True)
        with open(hist / "social_history.jsonl", "a") as fh:
            fh.write(json.dumps({"ts": int(time.time()), "coins": social}) + "\n")
        posts, seen = [], set()
        now = time.time()
        for topic in TOPICS:
            try:
                data = s.get(f"{BASE}/topic/{requests.utils.quote(topic)}/posts/v1", timeout=60).json().get("data", [])
            except (requests.RequestException, ValueError):
                continue
            for p in data:
                if p.get("post_type") != "tweet" or p.get("post_language") not in (None, "en", "de"):
                    continue
                link = str(p.get("post_link") or "")
                text = re.sub(r"\s+", " ", str(p.get("post_title") or "")).strip()
                if not link.startswith("https://") or not text or p.get("id") in seen or now - (p.get("post_created") or 0) > 36 * 3600:
                    continue
                handle = str(p.get("creator_name") or "")
                name = str(p.get("creator_display_name") or handle)
                news = handle.lower() in NEWS_ACCOUNTS
                if PROMO.search(text) or BRANDS.search(handle) or BRANDS.search(name) or not RELEVANT.search(text):
                    continue
                # übrige Accounts: kein Clickbait, mindestens zwei Krypto-Begriffe oder ein Cashtag
                hits = {m.group(0).lower() for m in CRYPTO.finditer(text)}
                if not news and (CLICKBAIT.search(text) or (len(hits) < 2 and not re.search(r"\$[A-Za-z]{2,6}\b", text))):
                    continue
                seen.add(p.get("id"))
                inter = p.get("interactions_24h") or p.get("interactions_total") or 0
                age_h = max(0.0, (now - (p.get("post_created") or now)) / 3600)
                score = inter * (2.0 if news else 1.0) / (1 + age_h / 12)  # Reichweite, Nachrichten-Accounts und Aktualität
                if len(text) > 280:
                    text = text[:278].rsplit(" ", 1)[0].rstrip(".,;:") + " …"
                posts.append({"author": name, "handle": handle, "followers": p.get("creator_followers"), "text": text, "link": link,
                              "ts": p.get("post_created"), "inter": inter, "sent": p.get("post_sentiment"), "topic": topic,
                              "news": news, "score": round(score)})
            time.sleep(0.3)
        posts.sort(key=lambda x: -x["score"])
        # höchstens 3 Posts je Account, damit der Feed nicht von einem Account dominiert wird
        per_author, kept = {}, []
        for x in posts:
            per_author[x["handle"]] = per_author.get(x["handle"], 0) + 1
            if per_author[x["handle"]] <= 3:
                kept.append(x)
        posts = kept
        (OUT / "social.json").write_text(json.dumps({"ts": int(time.time()), "coins": social, "posts": posts[:30]}, ensure_ascii=False, separators=(",", ":")))
        nh = history(s, coins)
        mark("lunarcrush", True, f"{len(social)} Coins, {len(posts)} Posts, Historie {nh} aktualisiert, {time.time() - t0:.0f}s")
        print("LunarCrush:", len(social), "Coins,", len(posts), "Posts")
    except Exception as e:
        mark("lunarcrush", False, str(e)[:200])
        raise


if __name__ == "__main__":
    main()
