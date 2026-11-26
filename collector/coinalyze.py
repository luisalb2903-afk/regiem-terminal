"""Derivate über alle großen Börsen via Coinalyze (Open Interest, Liquidationen, Long/Short-Verhältnis).

Braucht COINALYZE_API_KEY (kostenlos). Limit: 40 Abrufe pro Minute, jedes Symbol zählt als ein Abruf.
Je Coin werden die Perps auf Hyperliquid (H), Binance (A), Bybit (6) und OKX (3) zusammengezählt.
Aufruf: python -m collector.coinalyze [--full]
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections import defaultdict

import requests

from config import RAW
from collector.status import mark

BASE = "https://api.coinalyze.net/v1"
EXCH = ("H", "A", "6", "3")
TF = {"1d": ("daily", 86_400, 2400), "4h": ("4hour", 14_400, 830)}  # Intervall, Sekunden, Tage Historie beim ersten Lauf
DIR = RAW / "coinalyze"


class Client:
    def __init__(self, key: str, per_min: int = 38):
        self.s = requests.Session()
        self.s.headers["api_key"] = key
        self.per_min = per_min
        self.calls: list[tuple[float, int]] = []

    def get(self, path: str, params: dict, cost: int = 1):
        while True:
            now = time.time()
            self.calls = [(t, c) for t, c in self.calls if now - t < 61]
            if sum(c for _, c in self.calls) + cost <= self.per_min:
                break
            time.sleep(1)
        self.calls.append((time.time(), cost))
        for attempt in range(4):
            r = self.s.get(f"{BASE}/{path}", params=params, timeout=60)
            if r.status_code == 429:
                time.sleep(int(r.headers.get("Retry-After", 10)) + 1)
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError(f"Coinalyze {path}: Rate-Limit")


def symbol_map(cl: Client, coins: list[str]) -> dict[str, dict[str, str]]:
    p = DIR / "markets.json"
    if not p.exists() or time.time() - p.stat().st_mtime > 86_400:
        p.write_text(json.dumps(cl.get("future-markets", {})))
    mk = [m for m in json.loads(p.read_text()) if m.get("is_perpetual")]
    out = {}
    for coin in coins:
        bases = {coin, coin.upper()}
        if coin.startswith("k") and coin[1:].isupper():
            bases |= {coin[1:], "1000" + coin[1:]}
        sel = {}
        for ex in EXCH:
            cands = [m for m in mk if m["exchange"] == ex and m["base_asset"] in bases]
            if ex != "H":
                cands = [m for m in cands if m.get("margined") == "STABLE" and m.get("quote_asset") in ("USDT", "USDC", "USD")]
                cands.sort(key=lambda m: (m.get("quote_asset") != "USDT", m["symbol"]))
            if cands:
                sel[ex] = cands[0]["symbol"]
        out[coin] = sel
    return out


def fetch_series(cl: Client, path: str, symbols: list[str], interval: str, start: int, end: int, usd: bool) -> dict[str, list]:
    res = {}
    for i in range(0, len(symbols), 20):
        chunk = symbols[i:i + 20]
        params = {"symbols": ",".join(chunk), "interval": interval, "from": start, "to": end}
        if usd:
            params["convert_to_usd"] = "true"
        for row in cl.get(path, params, cost=len(chunk)):
            res[row["symbol"]] = row.get("history", [])
    return res


def write_atomic(path, text: str) -> None:
    """Erst in eine Hilfsdatei schreiben, dann umbenennen: parallele Leser sehen nie eine halbe Datei."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def merge(old: list[dict], new: list[dict]) -> list[dict]:
    m = {x["t"]: x for x in old}
    for x in new:
        m[x["t"]] = x
    return [m[t] for t in sorted(m)]


def main() -> None:
    key = os.environ.get("COINALYZE_API_KEY")
    if not key:
        mark("coinalyze", False, "kein COINALYZE_API_KEY")
        return
    full = "--full" in sys.argv
    DIR.mkdir(parents=True, exist_ok=True)
    coins = json.loads((RAW / "universe.json").read_text())
    cl = Client(key)
    t0 = time.time()
    try:
        smap = symbol_map(cl, coins)
        (DIR / "symbols.json").write_text(json.dumps(smap))
        now = int(time.time())
        only = sys.argv[sys.argv.index("--tf") + 1] if "--tf" in sys.argv else None
        for tf, (interval, step, days) in TF.items():
            if only and tf != only:
                continue
            cache = DIR / f"series_{tf}.json"
            store = json.loads(cache.read_text()) if cache.exists() and not full else {}
            syms = sorted({s for m in smap.values() for s in m.values()})
            lsr_syms = sorted({m["A"] for m in smap.values() if "A" in m})
            last = min((store.get("oi", {}).get(s, [{}])[-1].get("t", 0) for s in syms), default=0) if store else 0
            start = max(now - days * 86_400, last - 3 * step) if last else now - days * 86_400
            for kind, path, sy, usd in (("oi", "open-interest-history", syms, True), ("liq", "liquidation-history", syms, True),
                                        ("lsr", "long-short-ratio-history", lsr_syms, False)):
                got = fetch_series(cl, path, sy, interval, start, now, usd)
                print(f"{tf} {kind}: {len(got)} Märkte, {time.time() - t0:.0f}s", flush=True)
                bucket = store.setdefault(kind, {})
                for s, rows in got.items():
                    bucket[s] = merge(bucket.get(s, []), rows)
            write_atomic(cache, json.dumps(store, separators=(",", ":")))
            # je Coin zusammenfassen
            agg_dir = DIR / "agg"
            agg_dir.mkdir(exist_ok=True)
            for coin, m in smap.items():
                rows = defaultdict(lambda: {"oi": 0.0, "oi_hl": None, "liq_l": 0.0, "liq_s": 0.0, "lsr": None, "n": 0})
                for ex, s in m.items():
                    for x in store["oi"].get(s, []):
                        r = rows[x["t"]]
                        r["oi"] += float(x.get("c") or 0)
                        r["n"] += 1
                        if ex == "H":
                            r["oi_hl"] = float(x.get("c") or 0)
                    for x in store["liq"].get(s, []):
                        r = rows[x["t"]]
                        r["liq_l"] += float(x.get("l") or 0)
                        r["liq_s"] += float(x.get("s") or 0)
                if "A" in m:
                    for x in store["lsr"].get(m["A"], []):
                        rows[x["t"]]["lsr"] = float(x.get("r") or 0) or None
                out = [{"t": t, **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()}} for t, r in sorted(rows.items())]
                write_atomic(agg_dir / f"{coin}_{tf}.json", json.dumps(out, separators=(",", ":")))
        mark("coinalyze", True, f"{len(smap)} Coins, {sum(len(m) for m in smap.values())} Märkte, {time.time() - t0:.0f}s")
        print("Coinalyze fertig:", sum(len(m) for m in smap.values()), "Märkte", f"{time.time() - t0:.0f}s")
    except Exception as e:
        mark("coinalyze", False, str(e)[:200])
        raise


if __name__ == "__main__":
    main()
