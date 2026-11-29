"""Lädt bzw. aktualisiert alle Rohdaten. Aufruf: python -m collector.fetch_all [--funding-days 365]"""
from __future__ import annotations

import argparse
import json
import sys
import time

from . import sources as S


def splice(hl: list[dict], bn: list[dict], factor: float) -> list[dict]:
    """Binance-Historie vor den HL-Beginn setzen; Skalierung über den Überlappungszeitraum."""
    if not bn:
        return hl
    if not hl:
        return [{**k, **{f: k[f] * factor for f in "ohlc"}} for k in bn]
    first = hl[0]["t"]
    bmap = {k["t"]: k for k in bn}
    ratios = [h["c"] / bmap[h["t"]]["c"] for h in hl[:60] if h["t"] in bmap and bmap[h["t"]]["c"] > 0]
    if ratios:
        ratios.sort()
        factor = ratios[len(ratios) // 2]
    pre = [{"t": k["t"], "o": k["o"] * factor, "h": k["h"] * factor, "l": k["l"] * factor,
            "c": k["c"] * factor, "v": k["v"], "src": "binance"} for k in bn if k["t"] < first]
    return pre + hl


def merge(old: list[dict], new: list[dict]) -> list[dict]:
    m = {k["t"]: k for k in old}
    for k in new:
        m[k["t"]] = {**m.get(k["t"], {}), **k}
    return [m[t] for t in sorted(m)]


def log_context() -> None:
    """Hängt den aktuellen Markt-Kontext (OI, Funding, Premium) an die Historie an."""
    ctx = json.loads((S.RAW / "hl_context.json").read_text())
    with open(S.RAW / "context_history.jsonl", "a") as fh:
        fh.write(json.dumps({"ts": ctx["ts"], "rows": [{k: r[k] for k in ("coin", "markPx", "oiUsd", "funding", "premium", "volUsd24h")} for r in ctx["rows"]]}) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--funding-days", type=int, default=365)
    ap.add_argument("--skip-funding", action="store_true")
    ap.add_argument("--only-funding", action="store_true")
    ap.add_argument("--full", action="store_true", help="komplette Historie neu laden")
    a = ap.parse_args()

    uni = S.hl_universe(a.top)
    coins = [u["coin"] for u in uni]
    (S.RAW / "universe.json").write_text(json.dumps(coins))
    print("Universum:", ", ".join(coins), flush=True)
    log_context()

    if not a.only_funding:
        S.fear_greed()
        bsyms = None
        (S.RAW / "candles").mkdir(exist_ok=True)
        marker = S.RAW / "candles" / "_binance4h.json"
        done4h = set(json.loads(marker.read_text())) if marker.exists() else set()
        for coin in coins:
            t0 = time.time()
            f1, f4 = S.RAW / "candles" / f"{coin}_1d.json", S.RAW / "candles" / f"{coin}_4h.json"
            if f1.exists() and f4.exists() and not a.full:
                # inkrementell: nur die letzten Tage holen und zusammenführen
                d1 = merge(json.loads(f1.read_text()), S.hl_candles(coin, "1d", 10))
                h4 = merge(json.loads(f4.read_text()), S.hl_candles(coin, "4h", 4))
                bn = []
                if coin not in done4h:  # einmalig: 4H-Historie von Binance davorsetzen (mehr Trainingsdaten für HMM, MS-AR, Crash)
                    sym, fac = S.binance_symbol_for(coin)
                    if bsyms is None:
                        bsyms = S.binance_symbols()
                    if sym in bsyms and not any(k.get("src") == "binance" for k in h4[:1]):
                        h4 = splice(h4, S.binance_klines(sym, "4h", 1_514_764_800_000), fac)
                    done4h.add(coin)
            else:
                d1 = S.hl_candles(coin, "1d", 4000)
                h4 = S.hl_candles(coin, "4h", 830)
                sym, fac = S.binance_symbol_for(coin)
                if bsyms is None:
                    bsyms = S.binance_symbols()
                bn = S.binance_daily(sym) if sym in bsyms else []
                d1 = splice(d1, bn, fac)
                if sym in bsyms:
                    h4 = splice(h4, S.binance_klines(sym, "4h", 1_514_764_800_000), fac)
                done4h.add(coin)
            f1.write_text(json.dumps(d1))
            f4.write_text(json.dumps(h4))
            print(f"{coin:9s} 1D {len(d1):5d} (Binance {len(bn):5d})  4H {len(h4):5d}  {time.time()-t0:4.1f}s", flush=True)
        marker.write_text(json.dumps(sorted(done4h)))

    if not a.skip_funding:
        for i, coin in enumerate(coins):
            rows = S.hl_funding(coin, a.funding_days)
            print(f"Funding {i+1}/{len(coins)} {coin}: {len(rows)} Stunden", flush=True)
    print("fertig", flush=True)


if __name__ == "__main__":
    sys.exit(main())
