"""Spot-ETF-Zu- und Abflüsse (USA) über die SoSoValue-API.

Braucht SOSO_API_KEY. Die API liefert nur den letzten Monat; die Historie wird daher lokal fortgeschrieben.
Aufruf: python -m collector.etf
"""
from __future__ import annotations

import json
import os
import time

import requests

from config import OUT, RAW
from collector.status import mark

BASE = "https://openapi.sosovalue.com/openapi/v1"
SYMBOLS = ("BTC", "ETH", "SOL")


def fetch(symbol: str, key: str) -> list[dict]:
    r = requests.get(f"{BASE}/etfs/summary-history", params={"symbol": symbol, "country_code": "US", "limit": 300},
                     headers={"x-soso-api-key": key, "Accept": "application/json", "User-Agent": "RegimeTerminal/1.0"}, timeout=30)
    if r.status_code != 200 or "json" not in r.headers.get("content-type", ""):
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:120]}")
    j = r.json()
    rows = j.get("data", j) if isinstance(j, dict) else j
    if isinstance(rows, dict):
        rows = rows.get("list") or rows.get("items") or []
    return [{"date": x["date"], "inflow": float(x.get("total_net_inflow") or 0), "assets": float(x.get("total_net_assets") or 0),
             "traded": float(x.get("total_value_traded") or 0), "cum": float(x.get("cum_net_inflow") or 0)} for x in rows if x.get("date")]


def main() -> None:
    key = os.environ.get("SOSO_API_KEY")
    if not key:
        mark("sosovalue", False, "kein SOSO_API_KEY")
        print("SoSoValue: kein Schlüssel")
        return
    store = RAW / "etf"
    store.mkdir(parents=True, exist_ok=True)
    out = {"ts": int(time.time())}
    errors = []
    for sym in SYMBOLS:
        p = store / f"{sym}.json"
        hist = {x["date"]: x for x in (json.loads(p.read_text()) if p.exists() else [])}
        try:
            for x in fetch(sym, key):
                hist[x["date"]] = x
        except Exception as e:
            errors.append(f"{sym}: {e}")
        rows = [hist[d] for d in sorted(hist)]
        p.write_text(json.dumps(rows))
        if not rows:
            continue
        flows = [x["inflow"] for x in rows]
        streak = 0
        for f in reversed(flows):
            if streak == 0:
                streak = 1 if f > 0 else -1
            elif (f > 0) == (streak > 0):
                streak += 1 if streak > 0 else -1
            else:
                break
        out[sym] = {"date": rows[-1]["date"], "last": flows[-1], "sum5": sum(flows[-5:]), "sum20": sum(flows[-20:]),
                    "streak": streak, "assets": rows[-1]["assets"], "cum": rows[-1]["cum"],
                    "series": [round(f / 1e6, 1) for f in flows[-30:]], "source": "SoSoValue"}
        time.sleep(0.5)
    (OUT / "etf.json").write_text(json.dumps(out, separators=(",", ":")))
    mark("sosovalue", not errors and len(out) > 1, "; ".join(errors)[:200] or f"{len(out) - 1} ETF-Gruppen")
    print("ETF:", {k: v.get("last") for k, v in out.items() if isinstance(v, dict)}, errors[:1])


if __name__ == "__main__":
    main()
