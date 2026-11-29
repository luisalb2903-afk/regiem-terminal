"""Kombinationen der Modelle zu einem Konsens, alle walk-forward (Schätzung nur mit Daten, die zum Zeitpunkt bekannt waren).

Aufruf: python -m research.combo [1d|4h]
Auswahl nur auf der Entwicklungsperiode (bis Ende 2023). Die Jahre ab 2024 bleiben gesperrt (research.holdout).
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd
from scipy.special import ndtr
from sklearn.linear_model import LogisticRegression, Ridge

from research.metrics import line, stats
from research.panel import BPD, H, MODELS, load

BAR_MS = {"1d": 86_400_000, "4h": 14_400_000}


def zscores(P: pd.DataFrame, models=MODELS) -> pd.DataFrame:
    """Modellwerte zentriert auf −1 … 1, Crash umgedreht (hohes Risiko = negativ)."""
    Z = pd.DataFrame({m: (P[m] - 50) / 50 for m in models}, index=P.index)
    if "crash" in Z:
        Z["crash"] = -Z["crash"]
    return Z


def vote(P: pd.DataFrame, models=MODELS) -> pd.Series:
    """Bisheriger Konsens: Mehrheit der Stimmen (bull ab 50, Crash bull unter 50); n ≥ 3, Drittel-Regel."""
    B = pd.DataFrame({m: np.where(P[m].isna(), np.nan, (P[m] < 50) if m == "crash" else (P[m] >= 50)) for m in models}, index=P.index)
    n, k = B.notna().sum(1), B.sum(1)
    b = n // 3
    return pd.Series(np.where(n < 3, 0, np.where(k >= n - b, 1, np.where(k <= b, -1, 0))), index=P.index, dtype=float)


def walk_forward(P: pd.DataFrame, tf: str, fit, predict, label_bars: int, start_days: int = 730, step_days: int = 30) -> pd.Series:
    """Monatlich neu schätzen; Training nur mit Zeilen, deren Ergebnis bis T feststand."""
    bar = BAR_MS[tf]
    out = pd.Series(np.nan, index=P.index)
    t = P["t"].to_numpy()
    T = t.min() + start_days * 86_400_000
    while T <= t.max():
        tr = P.index[t + (label_bars + 1) * bar <= T]
        te = P.index[(t >= T) & (t < T + step_days * 86_400_000)]
        if len(tr) > 500 and len(te):
            mdl = fit(P.loc[tr])
            out.loc[te] = predict(mdl, P.loc[te])
        T += step_days * 86_400_000
    return out


# ------------------------------------------------------------------ Methoden
def avg_score(P, models=MODELS):
    return zscores(P, models).mean(axis=1)


def perf_weights(P: pd.DataFrame, tf: str, models=MODELS, window_days: int | None = None):
    """Gewicht je Modell = bisheriges Sharpe-Verhältnis seines eigenen Long/Short-Signals (nur Vergangenheit, negativ -> 0)."""
    Z = zscores(P, models)
    rn = (P["r1"] / P["sig"]).clip(-5, 5)
    daily = pd.DataFrame({m: (np.sign(Z[m]) * rn).groupby(P["t"]).mean() for m in models})
    bar = BAR_MS[tf]
    W = {}

    def fit(tr):
        T = tr["t"].max() + 2 * bar
        d = daily[daily.index + 2 * bar <= T]
        if window_days:
            d = d[d.index > T - window_days * 86_400_000]
        sh = (d.mean() / d.std()).clip(lower=0).fillna(0)
        W[T] = sh
        return sh

    def predict(w, te):
        z = zscores(te, models)
        num = (z * w).sum(axis=1, min_count=1)
        den = (z.notna() * w).sum(axis=1)
        return num / den.replace(0, np.nan)

    s = walk_forward(P, tf, fit, predict, label_bars=1)
    return s, W


def ridge(P: pd.DataFrame, tf: str, models=MODELS, alpha: float = 10.0, label: str = "rH"):
    hb = H[tf] if label == "rH" else 1

    def target(df):
        return (df[label] / (df["sig"] * np.sqrt(hb))).clip(-4, 4)

    def fit(tr):
        tr = tr[tr[label].notna() & tr["sig"].notna()]
        X = zscores(tr, models).fillna(0)
        m = Ridge(alpha=alpha).fit(X, target(tr))
        sd = float(np.std(m.predict(X))) or 1e-9
        return m, sd

    def predict(ms, te):
        m, sd = ms
        return pd.Series(m.predict(zscores(te, models).fillna(0)) / sd, index=te.index)

    return walk_forward(P, tf, fit, predict, label_bars=hb)


def logit(P: pd.DataFrame, tf: str, models=MODELS, C: float = 0.5):
    hb = H[tf]

    def fit(tr):
        tr = tr[tr["rH"].notna()]
        X = zscores(tr, models).fillna(0)
        y = (tr["rH"] > 0).astype(int)
        m = LogisticRegression(C=C, max_iter=300).fit(X, y)
        return m, float(y.mean())

    def predict(ms, te):
        m, base = ms
        p = m.predict_proba(zscores(te, models).fillna(0))[:, 1]
        return pd.Series((p - base) * 4, index=te.index)  # grob auf −1 … 1 skaliert

    return walk_forward(P, tf, fit, predict, label_bars=hb)


def to_pos(score: pd.Series, thr: float) -> pd.Series:
    return pd.Series(np.where(score > thr, 1.0, np.where(score < -thr, -1.0, 0.0)), index=score.index).where(score.notna(), 0.0)


def main(tf: str = "1d") -> None:
    P = load(tf)
    print(f"== {tf}: Entwicklungsperiode bis Ende 2023 ==")
    print(line("Konsens bisher (Mehrheit)", stats(P, vote(P), tf)))
    for m in MODELS:
        z = zscores(P)[m]
        print(line(f"  nur {m}", stats(P, to_pos(z, 0.0), tf)))
    a = avg_score(P)
    for thr in (0.0, 0.1, 0.2, 0.3):
        print(line(f"Durchschnitt, Schwelle {thr}", stats(P, to_pos(a, thr), tf)))
    pw, _ = perf_weights(P, tf)
    for thr in (0.0, 0.1, 0.2, 0.3):
        print(line(f"Gewichte n. Bilanz, Schw. {thr}", stats(P, to_pos(pw, thr), tf)))
    pw3, _ = perf_weights(P, tf, window_days=3 * 365)
    for thr in (0.0, 0.2):
        print(line(f"Gew. 3 J. Fenster, Schw. {thr}", stats(P, to_pos(pw3, thr), tf)))
    for alpha in (10.0, 1000.0):
        rg = ridge(P, tf, alpha=alpha)
        for thr in (0.0, 0.5, 1.0):
            print(line(f"Ridge a={alpha:g}, Schw. {thr}", stats(P, to_pos(rg, thr), tf)))
    lg = logit(P, tf)
    for thr in (0.0, 0.05, 0.1):
        print(line(f"Logit, Schw. {thr}", stats(P, to_pos(lg, thr), tf)))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "1d")
