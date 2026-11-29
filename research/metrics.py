"""Einheitliche Bewertung von Signalen auf dem Panel.

pos: Position je Zeile (−1 … 1), entschieden am Kerzenschluss, gehalten über die nächste Kerze.
Portfolio: jeder Coin mit Daten bekommt den gleichen Anteil; flache Coins zählen mit 0.
Zwei Sichten:
  roh       gleiches Kapital je Coin (so wie man handeln würde)
  risiko    gleiches Risiko je Coin (Rendite durch rückblickende Schwankung geteilt), damit wenige wilde Coins nicht alles bestimmen
Kosten: 0,065 % je Seite (Hyperliquid-Taker 0,045 % plus Slippage) auf jede Positionsänderung.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from research.panel import BPD, DEV_END

COST = 0.00065


def portfolio(P: pd.DataFrame, pos: pd.Series, tf: str, risk: bool = False) -> pd.Series:
    pos = pos.fillna(0.0).clip(-1, 1)
    prev = pos.groupby(P["coin"]).shift(1).fillna(0.0)
    if risk:
        # Zielrisiko 2 % je Tag (1D) bzw. entsprechend je 4H-Kerze; Hebel je Coin begrenzt
        tgt = 0.02 / np.sqrt(BPD[tf])
        lev = (tgt / P["sig"]).clip(upper=3.0)
        gross = pos * lev * P["r1"] - COST * (pos * lev - prev * lev.groupby(P["coin"]).shift(1).fillna(lev)).abs()
    else:
        gross = pos * P["r1"] - COST * (pos - prev).abs()
    ok = P["r1"].notna() & P["sig"].notna()
    return gross[ok].groupby(P.loc[ok, "t"]).mean()


def stats(P: pd.DataFrame, pos: pd.Series, tf: str, period: str = "dev") -> dict:
    sel = {"dev": P["t"] < DEV_END, "test": P["t"] >= DEV_END, "all": P["t"] > 0}[period]
    Pp, pp = P[sel], pos[sel]
    bpy = 365 * BPD[tf]
    out = {}
    for name, risk in (("roh", False), ("risiko", True)):
        d = portfolio(Pp, pp, tf, risk)
        eq = np.exp(d.cumsum())  # Log-Renditen
        mdd = float((eq / eq.cummax() - 1).min()) if len(eq) else np.nan
        out[name] = {"pa": d.mean() * bpy, "sharpe": d.mean() / d.std() * np.sqrt(bpy) if d.std() > 0 else np.nan, "mdd": mdd}
        if name == "risiko":
            yr = pd.to_datetime(d.index, unit="ms").year
            ym = d.groupby(yr).mean()
            out["jahre"] = f"{int((ym > 0).sum())}/{len(ym)}"
            out["jahr_pa"] = {int(k): round(v * bpy * 100) for k, v in ym.items()}
    # Trefferquote wie im Terminal: Richtung des Signals gegen die Rendite der nächsten H Kerzen
    s = np.sign(pp)
    act = (s != 0) & Pp["rH"].notna()
    out["treffer"] = float((np.sign(Pp.loc[act, "rH"]) == s[act]).mean()) if act.any() else np.nan
    out["aktiv"] = float((s != 0).mean())
    chg = (pp.fillna(0) - pp.groupby(Pp["coin"]).shift(1).fillna(0)).abs()
    out["wechsel_pa"] = float(chg.mean() * bpy)
    return out


def line(name: str, st: dict) -> str:
    r, k = st["roh"], st["risiko"]
    return (f"{name:28s} roh {r['pa'] * 100:6.1f} % p.a. (Sharpe {r['sharpe']:4.2f}, MaxDD {r['mdd'] * 100:5.0f} %) | "
            f"risikogleich Sharpe {k['sharpe']:4.2f} | Treffer {st['treffer'] * 100:4.1f} % | aktiv {st['aktiv'] * 100:3.0f} % | "
            f"Wechsel {st['wechsel_pa']:5.1f}/J | Jahre+ {st['jahre']}")
