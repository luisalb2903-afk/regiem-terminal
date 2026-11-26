"""Startseite: Tageslage, heißeste Coins und Termine.

Heat-Score = ln(Volumen heute / Ø-Volumen 30 Tage) + 0,5 × |24h-Bewegung in Tages-Volatilitäten|.
Aufruf: python -m models.home   (nach models.build und collector.news)
"""
from __future__ import annotations

import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from collector import sources as S

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "data"

# Wichtige US-Termine (offizielle Kalender von BLS und Fed); Zeiten in UTC
KEY_EVENTS = [
    ("2026-12-04T13:30:00", "US-Arbeitsmarktbericht (NFP) für November", "USD"),
    ("2026-12-09T19:00:00", "Fed-Zinsentscheid mit Projektionen und Pressekonferenz", "USD"),
    ("2026-12-10T13:30:00", "US-Inflation (CPI) für November", "USD"),
    ("2026-12-15T13:30:00", "US-Erzeugerpreise (PPI) für November", "USD"),
    ("2027-01-08T13:30:00", "US-Arbeitsmarktbericht (NFP) für Dezember", "USD"),
    ("2027-01-13T13:30:00", "US-Inflation (CPI) für Dezember", "USD"),
]
FNG_LABEL = [(25, "Extreme Angst"), (45, "Angst"), (56, "Neutral"), (76, "Gier"), (101, "Extreme Gier")]


def fng_label(v: int) -> str:
    return next(lbl for lim, lbl in FNG_LABEL if v < lim)


def main() -> None:
    summ = json.loads((OUT / "summary.json").read_text())
    now = time.time()
    rows = []
    for e in summ["coins"]:
        coin = e["coin"]
        p = S.RAW / "candles" / f"{coin}_1d.json"
        if not p.exists() or not e.get("px") or not e.get("prev"):
            continue
        k = json.loads(p.read_text())
        closed = [x for x in k if x["t"] + 86_400_000 <= now * 1000][-31:]
        if len(closed) < 10:
            continue
        usd = [x["v"] * x["c"] for x in closed[-30:]]
        avg = float(np.mean(usd)) if usd else 0
        c = np.array([x["c"] for x in closed])
        sd = float(np.std(np.diff(np.log(c)))) or 0.03
        chg = e["px"] / e["prev"] - 1
        ratio = (e.get("vol") or 0) / avg if avg > 0 else 1.0
        move = abs(math.log(1 + chg)) / sd
        heat = math.log(max(ratio, 0.05)) + 0.5 * move
        rows.append({"coin": coin, "px": e["px"], "chg": chg, "volRatio": round(ratio, 2), "move": round(move, 2),
                     "heat": round(heat, 3), "vol": e.get("vol"), "oi": e.get("oi"), "fund": e.get("fund")})
    rows.sort(key=lambda r: -r["heat"])
    oi_tot = sum(e.get("oi") or 0 for e in summ["coins"])
    fund_w = sum((e.get("fund") or 0) * (e.get("oi") or 0) for e in summ["coins"]) / oi_tot if oi_tot else 0
    fng = summ["fng"]["v"]
    up = sum(1 for e in summ["coins"] if e.get("px") and e.get("prev") and e["px"] > e["prev"])
    events = []
    try:
        cal = json.loads((OUT / "calendar.json").read_text())["events"]
    except (OSError, json.JSONDecodeError, KeyError):
        cal = []
    for e in cal:
        if e["ts"] >= now - 2 * 3600:
            events.append({**e, "key": e["impact"] == "High"})
    for iso, title, cc in KEY_EVENTS:
        ts = int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp())
        if ts >= now - 2 * 3600 and not any(abs(ts - x["ts"]) < 3600 and x["cc"] == cc and x["impact"] == "High" for x in events):
            events.append({"ts": ts, "title": title, "cc": cc, "impact": "High", "forecast": "", "previous": "", "key": True})
    events.sort(key=lambda x: x["ts"])
    home = {
        "ts": int(now), "hot": rows[:5], "heat_all": [{"coin": r["coin"], "heat": r["heat"]} for r in rows],
        "stats": {"oi": oi_tot, "vol": sum(e.get("vol") or 0 for e in summ["coins"]), "fund_w": fund_w,
                  "fng": fng, "fng_label": fng_label(fng), "up": up, "n": len(summ["coins"])},
        "events": events[:10],
    }
    (OUT / "home.json").write_text(json.dumps(home, ensure_ascii=False, separators=(",", ":")))
    print("Top 5:", ", ".join(f"{r['coin']} ({r['volRatio']}x, {100*r['chg']:+.1f}%)" for r in rows[:5]), "| Termine:", len(events))


if __name__ == "__main__":
    main()
