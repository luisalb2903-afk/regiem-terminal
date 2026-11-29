"""Konsens aus allen Modellen: Durchschnitt statt Mehrheitsabstimmung.

Jedes Modell wird um seine Schwelle (50) zentriert und auf −1 … 1 gebracht (Crash umgedreht); der Konsens-Score ist
50 + 50 × Durchschnitt, also wieder 0–100. Getestet walk-forward, Auswahl nur bis Ende 2023, geprüft an 2024–2026
(research/combo.py, research/combo2.py): 1D Sharpe risikogleich 0,31 -> 0,60, 4H 0,34 -> 0,77 in den gesperrten Jahren.

1D: bullish über 55, bearish unter 45.
4H: Hysterese gegen Hin-und-Her: bullish erst über 65 und bleibt es bis unter 55; bearish erst unter 35, bis über 45.
"""
from __future__ import annotations

import numpy as np

MODELS = ["sent", "mom", "crash", "hmm", "atr", "msar", "pos"]
INV = {"crash"}
BANDS = {"1d": (55.0, 55.0), "4h": (65.0, 55.0)}  # (Einstieg, Ausstieg) für bullish; bearish gespiegelt um 50
MIN_MODELS = 3


def score(m: dict, thr: dict | None = None) -> np.ndarray:
    """m: Modellname -> Wert oder Array (0–100, NaN/None = fehlt). Ergebnis immer als Array: Score 0–100 (NaN bei < 3 Modellen)."""
    zs = []
    for k in MODELS:
        if m.get(k) is None:
            continue
        v = np.atleast_1d(np.asarray(m[k], dtype=float))
        t = (thr or {}).get(k, 50.0)
        zs.append(((t - v) if k in INV else (v - t)) / 50.0)
    if not zs:
        return np.array([np.nan])
    Z = np.vstack(zs)
    n = np.sum(np.isfinite(Z), axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        s = 50 + 50 * np.nansum(Z, axis=0) / n
    return np.where(n >= MIN_MODELS, np.clip(s, 0, 100), np.nan)


def regime(s: np.ndarray, tf: str) -> np.ndarray:
    """Regime je Kerze (1 bullish, 0 neutral, −1 bearish, NaN ohne Wertung), mit Hysterese laut BANDS."""
    enter, exit_ = BANDS[tf]
    out = np.full(len(s), np.nan)
    pos = 0
    for i, v in enumerate(s):
        if not np.isfinite(v):
            pos = 0
            continue
        if pos == 1 and v < exit_:
            pos = 0
        elif pos == -1 and v > 100 - exit_:
            pos = 0
        if pos == 0:
            pos = 1 if v > enter else -1 if v < 100 - enter else 0
        out[i] = pos
    return out
