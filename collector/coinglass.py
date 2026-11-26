"""CoinGlass (Startup-Plan): Hyperliquid-Whales, Whale-Alarme, ETF-Flüsse und Taker-Kauf/Verkauf über alle Börsen.

Braucht COINGLASS_API_KEY. Limit im Startup-Plan: 80 Abrufe pro Minute.
Aufruf: python -m collector.coinglass
"""
from __future__ import annotations

import json
import os
import time
from collections import defaultdict

import requests

from config import OUT, RAW
from collector.status import mark

BASE = "https://open-api-v4.coinglass.com"
EXCH = "Binance,OKX,Bybit,Hyperliquid"


class CG:
    def __init__(self, key: str):
        self.s = requests.Session()
        self.s.headers.update({"CG-API-KEY": key, "accept": "application/json"})
        self.last = 0.0

    def get(self, path: str, params: dict | None = None):
        wait = 0.8 - (time.time() - self.last)  # unter 80/min bleiben
        if wait > 0:
            time.sleep(wait)
        self.last = time.time()
        r = self.s.get(BASE + path, params=params or {}, timeout=60)
        j = r.json()
        if str(j.get("code")) != "0":
            raise RuntimeError(f"{path}: {j.get('code')} {j.get('msg')}")
        return j.get("data")


def whales(cg: CG, coins: list[str]) -> dict:
    pos = cg.get("/api/hyperliquid/whale-position")
    alerts = cg.get("/api/hyperliquid/whale-alert")
    per = defaultdict(lambda: {"long": 0.0, "short": 0.0, "n_long": 0, "n_short": 0, "lev_w": 0.0, "pnl": 0.0, "positions": []})
    for p in pos:
        c = str(p.get("symbol"))
        v = abs(float(p.get("position_value_usd") or 0))
        side = "long" if float(p.get("position_size") or 0) > 0 else "short"
        a = per[c]
        a[side] += v
        a["n_" + side] += 1
        a["lev_w"] += v * float(p.get("leverage") or 0)
        a["pnl"] += float(p.get("unrealized_pnl") or 0)
        a["positions"].append({"side": side, "value": round(v), "entry": p.get("entry_price"), "liq": p.get("liq_price"),
                               "lev": p.get("leverage"), "pnl": round(float(p.get("unrealized_pnl") or 0)), "user": str(p.get("user", ""))[:10]})
    out = {}
    for c, a in per.items():
        tot = a["long"] + a["short"]
        ps = sorted(a["positions"], key=lambda x: -x["value"])
        out[c] = {"long": round(a["long"]), "short": round(a["short"]), "n_long": a["n_long"], "n_short": a["n_short"],
                  "avg_lev": round(a["lev_w"] / tot, 1) if tot else None, "pnl": round(a["pnl"]),
                  "top": ps[:8], "liqs": [[x["liq"], x["value"], x["side"]] for x in ps if x.get("liq")][:120]}
    al = sorted(alerts, key=lambda x: -(x.get("create_time") or 0))[:40]
    alerts_out = [{"coin": x.get("symbol"), "side": "long" if float(x.get("position_size") or 0) > 0 else "short",
                   "action": "open" if x.get("position_action") == 1 else "close", "value": round(float(x.get("position_value_usd") or 0)),
                   "entry": x.get("entry_price"), "liq": x.get("liq_price"), "ts": int((x.get("create_time") or 0) / 1000)} for x in al]
    return {"coins": out, "alerts": alerts_out, "n_positions": len(pos)}


def etf_flows(cg: CG) -> dict:
    res = {}
    for sym, path in (("BTC", "/api/etf/bitcoin/flow-history"), ("ETH", "/api/etf/ethereum/flow-history")):
        try:
            rows = sorted(cg.get(path), key=lambda x: x["timestamp"])
        except Exception as e:  # ETH ist optional
            res[sym + "_error"] = str(e)[:120]
            continue
        flows = [float(x.get("flow_usd") or 0) for x in rows]
        streak = 0
        for f in reversed(flows):
            if streak == 0:
                streak = 1 if f > 0 else -1
            elif (f > 0) == (streak > 0):
                streak += 1 if streak > 0 else -1
            else:
                break
        res[sym] = {"date": time.strftime("%Y-%m-%d", time.gmtime(rows[-1]["timestamp"] / 1000)), "last": flows[-1],
                    "sum5": sum(flows[-5:]), "sum20": sum(flows[-20:]), "streak": streak, "series": [round(f / 1e6, 1) for f in flows[-30:]],
                    "source": "CoinGlass"}
    return res


def taker(cg: CG, coins: list[str]) -> None:
    """Taker-Kauf- und Verkaufsvolumen je Coin (alle großen Börsen) für Kaufdruck/CVD."""
    store = RAW / "coinglass"
    store.mkdir(parents=True, exist_ok=True)
    for tf, interval in (("1d", "1d"), ("4h", "4h")):
        p = store / f"taker_{tf}.json"
        data = json.loads(p.read_text()) if p.exists() else {}
        for c in coins:
            try:
                rows = cg.get("/api/futures/aggregated-taker-buy-sell-volume/history",
                              {"symbol": c[1:] if c.startswith("k") and c[1:].isupper() else c, "interval": interval, "limit": 1000, "exchange_list": EXCH})
            except Exception:
                continue
            m = {int(r["time"]): [round(float(r["aggregated_buy_volume_usd"])), round(float(r["aggregated_sell_volume_usd"]))] for r in rows}
            old = {int(k): v for k, v in data.get(c, {}).items()}
            old.update(m)
            data[c] = {str(k): old[k] for k in sorted(old)}
        p.write_text(json.dumps(data, separators=(",", ":")))


def main() -> None:
    key = os.environ.get("COINGLASS_API_KEY")
    if not key:
        mark("coinglass", False, "kein COINGLASS_API_KEY")
        return
    cg = CG(key)
    coins = json.loads((RAW / "universe.json").read_text())
    t0 = time.time()
    errs = []
    try:
        w = whales(cg, coins)
        (OUT / "whales.json").write_text(json.dumps({"ts": int(time.time()), **w}, separators=(",", ":")))
    except Exception as e:
        errs.append(f"Whales: {e}")
    try:
        etf = etf_flows(cg)
        prev = json.loads((OUT / "etf.json").read_text()) if (OUT / "etf.json").exists() else {}
        for k, v in etf.items():  # SoSoValue hat Vorrang, CoinGlass füllt fehlende oder ältere Tage
            if not k.endswith("_error") and (k not in prev or str(prev[k].get("date", "")) < v["date"] or prev[k].get("source") == "CoinGlass"):
                prev[k] = v
        prev["ts"] = int(time.time())
        (OUT / "etf.json").write_text(json.dumps(prev, separators=(",", ":")))
    except Exception as e:
        errs.append(f"ETF: {e}")
    if "--skip-taker" not in os.sys.argv:
        try:
            taker(cg, coins)
        except Exception as e:
            errs.append(f"Taker: {e}")
    mark("coinglass", not errs, "; ".join(errs)[:200] or f"Whales, ETF, Taker in {time.time() - t0:.0f}s")
    print("CoinGlass:", "ok" if not errs else errs)


if __name__ == "__main__":
    main()
