"""Datenquellen: Hyperliquid (Kerzen, Funding, Live-Kontext), Binance (lange Tageshistorie), Fear & Greed.

Alle Funktionen sind idempotent und schreiben/lesen JSON im Rohdaten-Ordner, damit der Server
inkrementell aktualisieren kann.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import requests

HL_INFO = "https://api.hyperliquid.xyz/info"
BINANCE = "https://data-api.binance.vision/api/v3"
FNG = "https://api.alternative.me/fng/?limit=0&format=json"

from config import RAW

_session = requests.Session()
_session.headers["Content-Type"] = "application/json"


class Throttle:
    """Hält das Hyperliquid-Gewichtslimit (1200/min) mit Reserve ein."""

    def __init__(self, per_minute: int = int(os.environ.get("HLT_WEIGHT_PER_MIN", 900))):
        self.per_minute = per_minute
        self.events: list[tuple[float, int]] = []

    def wait(self, weight: int) -> None:
        while True:
            now = time.time()
            self.events = [(t, w) for t, w in self.events if now - t < 60]
            if sum(w for _, w in self.events) + weight <= self.per_minute:
                self.events.append((now, weight))
                return
            time.sleep(0.5)


_throttle = Throttle()


def hl_post(body: dict, weight: int = 20, retries: int = 6):
    for attempt in range(retries):
        _throttle.wait(weight)
        try:
            r = _session.post(HL_INFO, data=json.dumps(body), timeout=30)
            if r.status_code == 429:
                time.sleep(5 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Hyperliquid-Anfrage fehlgeschlagen: {body}")


# ---------------------------------------------------------------- Hyperliquid
def hl_universe(top_n: int = 40) -> list[dict]:
    """Aktive Perps, sortiert nach Open Interest (USD)."""
    meta, ctxs = hl_post({"type": "metaAndAssetCtxs"})
    rows = []
    for u, c in zip(meta["universe"], ctxs):
        if u.get("isDelisted"):
            continue
        px = float(c.get("markPx") or 0)
        rows.append({
            "coin": u["name"],
            "maxLeverage": u.get("maxLeverage"),
            "markPx": px,
            "oraclePx": float(c.get("oraclePx") or 0),
            "funding": float(c.get("funding") or 0),
            "premium": float(c.get("premium") or 0),
            "oiUsd": float(c.get("openInterest") or 0) * px,
            "volUsd24h": float(c.get("dayNtlVlm") or 0),
            "prevDayPx": float(c.get("prevDayPx") or 0),
        })
    rows.sort(key=lambda r: -r["oiUsd"])
    (RAW / "hl_context.json").write_text(json.dumps({"ts": int(time.time() * 1000), "rows": rows}))
    return rows[:top_n]


def hl_candles(coin: str, interval: str, days: int) -> list[dict]:
    end = int(time.time() * 1000)
    start = end - days * 86_400_000
    per_day = {"1d": 1, "4h": 6, "1h": 24}.get(interval, 24)
    weight = 20 + min(5000, days * per_day) // 60 + 1
    data = hl_post({"type": "candleSnapshot", "req": {"coin": coin, "interval": interval,
                                                      "startTime": start, "endTime": end}}, weight=weight)
    out = [{"t": int(k["t"]), "o": float(k["o"]), "h": float(k["h"]), "l": float(k["l"]),
            "c": float(k["c"]), "v": float(k["v"])} for k in data]
    out.sort(key=lambda k: k["t"])
    return out


def hl_funding(coin: str, days: int, cache: Path | None = None) -> list[dict]:
    """Stündliche Funding-Historie (inkrementell, max. 500 Einträge je Anfrage)."""
    cache = cache or RAW / "funding" / f"{coin}.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = json.loads(cache.read_text()) if cache.exists() else []
    now = int(time.time() * 1000)
    start = now - days * 86_400_000
    if rows and rows[0]["t"] <= start + 3_600_000:
        start = rows[-1]["t"] + 1
    else:
        rows = []
    while start < now - 3_600_000:
        batch = hl_post({"type": "fundingHistory", "coin": coin, "startTime": start}, weight=45)
        if not batch:
            break
        for b in batch:
            rows.append({"t": int(b["time"]), "f": float(b["fundingRate"]), "p": float(b.get("premium") or 0)})
        start = int(batch[-1]["time"]) + 1
        if len(batch) < 500:
            break
    dedup = {r["t"]: r for r in rows}
    rows = [dedup[k] for k in sorted(dedup)]
    cache.write_text(json.dumps(rows))
    return rows


# ---------------------------------------------------------------- Binance (lange Historie)
def binance_symbols() -> set[str]:
    r = _session.get(f"{BINANCE}/exchangeInfo", params={"permissions": "SPOT"}, timeout=30)
    r.raise_for_status()
    return {s["symbol"] for s in r.json()["symbols"] if s["status"] == "TRADING" and s["quoteAsset"] == "USDT"}


def binance_daily(symbol: str) -> list[dict]:
    out, start = [], 1_500_000_000_000  # Juli 2017
    while True:
        r = _session.get(f"{BINANCE}/klines", params={"symbol": symbol, "interval": "1d",
                                                       "startTime": start, "limit": 1000}, timeout=30)
        r.raise_for_status()
        ks = r.json()
        if not ks:
            break
        out += [{"t": int(k[0]), "o": float(k[1]), "h": float(k[2]), "l": float(k[3]),
                 "c": float(k[4]), "v": float(k[5])} for k in ks]
        if len(ks) < 1000:
            break
        start = ks[-1][0] + 1
        time.sleep(0.2)
    return out


def binance_klines(symbol: str, interval: str, start: int) -> list[dict]:
    """Spot-Kerzen beliebiger Länge ab start (ms), seitenweise."""
    out = []
    while True:
        r = _session.get(f"{BINANCE}/klines", params={"symbol": symbol, "interval": interval, "startTime": start, "limit": 1000}, timeout=30)
        r.raise_for_status()
        ks = r.json()
        if not ks:
            break
        out += [{"t": int(k[0]), "o": float(k[1]), "h": float(k[2]), "l": float(k[3]), "c": float(k[4]), "v": float(k[5])} for k in ks]
        if len(ks) < 1000:
            break
        start = ks[-1][0] + 1
        time.sleep(0.15)
    return out


def binance_symbol_for(coin: str) -> tuple[str, float]:
    """HL-Name -> (Binance-Symbol, Preisfaktor). kPEPE = 1000 PEPE."""
    if coin.startswith("k") and coin[1:].isupper():
        return f"{coin[1:]}USDT", 1000.0
    return f"{coin}USDT", 1.0


# ---------------------------------------------------------------- Sentiment
def fear_greed() -> list[dict]:
    r = _session.get(FNG, timeout=30)
    r.raise_for_status()
    rows = [{"t": int(d["timestamp"]) * 1000, "v": int(d["value"])} for d in r.json()["data"]]
    rows.sort(key=lambda d: d["t"])
    (RAW / "fear_greed.json").write_text(json.dumps(rows))
    return rows
