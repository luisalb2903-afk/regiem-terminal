"""Zweite Runde: Durchschnitt der Modelle verfeinern (Auswahl, Überzeugung, Hysterese) und relative Stärke als neues Modell.

Aufruf: python -m research.combo2 [1d|4h]   (nur Entwicklungsperiode)
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from research.combo import to_pos, vote, zscores
from research.metrics import line, stats
from research.panel import BPD, MODELS, load


def rel_strength(P: pd.DataFrame, tf: str) -> pd.Series:
    """Relative Stärke: risikobereinigtes Momentum (7/30/90 Tage) im Vergleich zu allen anderen Coins zum selben Zeitpunkt, 0–100."""
    b = BPD[tf]
    lc = np.log(P["c"])
    parts = []
    for d in (7, 30, 90):
        r = lc - lc.groupby(P["coin"]).shift(d * b)
        parts.append(r / (P["sig"] * np.sqrt(d * b)))
    m = pd.concat(parts, axis=1).mean(axis=1, skipna=False)
    rk = m.groupby(P["t"]).rank(pct=True)
    n = m.groupby(P["t"]).transform("count")
    return (100 * rk).where(n >= 8)


def hysteresis(score: pd.Series, coin: pd.Series, enter: float, exit_: float) -> pd.Series:
    """Einstieg erst ab |score| > enter, Ausstieg erst, wenn der Score unter exit_ (bzw. über −exit_) fällt."""
    out = np.zeros(len(score))
    s = score.to_numpy()
    cv = coin.to_numpy()
    pos, last = 0.0, None
    for i in range(len(s)):
        if cv[i] != last:
            pos, last = 0.0, cv[i]
        v = s[i]
        if not np.isfinite(v):
            pos = 0.0
        elif pos == 0:
            pos = 1.0 if v > enter else -1.0 if v < -enter else 0.0
        elif pos > 0 and v < exit_:
            pos = -1.0 if v < -enter else 0.0
        elif pos < 0 and v > -exit_:
            pos = 1.0 if v > enter else 0.0
        out[i] = pos
    return pd.Series(out, index=score.index)


def main(tf: str = "1d") -> None:
    P = load(tf).sort_values(["coin", "t"]).reset_index(drop=True)
    P["rs"] = rel_strength(P, tf)
    Z = zscores(P, MODELS + ["rs"])
    print(f"== {tf}: Entwicklungsperiode bis Ende 2023 ==")
    print(line("Konsens bisher (Mehrheit)", stats(P, vote(P), tf)))
    print(line("  nur rel. Stärke", stats(P, to_pos(Z["rs"], 0.0), tf)))
    sets = {
        "alle 7": MODELS,
        "ohne Crash": [m for m in MODELS if m != "crash"],
        "ohne Crash, MS-AR": [m for m in MODELS if m not in ("crash", "msar")],
        "alle 7 + rel. Stärke": MODELS + ["rs"],
        "ohne Crash + rel. St.": [m for m in MODELS if m != "crash"] + ["rs"],
    }
    for name, ms in sets.items():
        a = Z[ms].mean(axis=1)
        print(line(f"Ø {name}, Schw. 0.1", stats(P, to_pos(a, 0.1), tf)))
    best = Z[[m for m in MODELS if m != "crash"] + ["rs"]].mean(axis=1)
    for full in (0.2, 0.3, 0.4):
        conv = (best / full).clip(-1, 1).where(best.notna(), 0)
        print(line(f"  Überzeugung (voll ab {full})", stats(P, conv, tf)))
    for enter, ex in ((0.1, 0.0), (0.15, 0.0), (0.15, 0.05), (0.2, 0.05)):
        print(line(f"  Hysterese rein {enter} raus {ex}", stats(P, hysteresis(best, P["coin"], enter, ex), tf)))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "1d")
