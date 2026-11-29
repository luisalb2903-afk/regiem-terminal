"""Walk-forward-Prüfung der Modell-Änderungen: Sentiment je Coin, volatilitätsbezogenes Crash-Modell, Funding-Ausreißer.

Kennzahl wie im Terminal: Signal am Kerzenschluss, Position ab der nächsten Kerze (long > 50, short < 50),
gleichgewichtet über alle Coins. Keine Kosten (es geht um den Vergleich der Varianten).
Aufruf: python -m research.eval_models
"""
from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd
from scipy.special import ndtr
from sklearn.metrics import roc_auc_score

from config import RAW
from models import build as B
from models import engine as E

TF = "1d"
CFG = E.TF[TF]


def social(coin: str, t: np.ndarray, c: np.ndarray) -> pd.DataFrame | None:
    p = RAW / "lunarcrush" / "ts" / f"{coin}.json"
    if not p.exists():
        return None
    d = pd.DataFrame(json.loads(p.read_text()))
    d["t"] = d["t"] * 1000
    d = d.set_index("t").reindex(t)
    return d


def sent_scores(d: pd.DataFrame) -> dict[str, np.ndarray]:
    out = {}
    s = d["sent"].astype(float)
    ema = s.ewm(span=7, min_periods=5).mean()
    mu, sd = s.rolling(90, min_periods=60).mean(), s.rolling(90, min_periods=60).std()
    out["coin_trend"] = 100 * ndtr(((ema - mu) / sd).to_numpy())
    out["coin_contra"] = 100 - out["coin_trend"]
    it = np.log(d["inter"].astype(float).clip(lower=1))
    z = (it.ewm(span=7, min_periods=5).mean() - it.rolling(90, min_periods=60).mean()) / it.rolling(90, min_periods=60).std()
    out["inter_trend"] = 100 * ndtr(z.to_numpy())
    g = d["gs"].astype(float)
    zg = (g.ewm(span=7, min_periods=5).mean() - g.rolling(90, min_periods=60).mean()) / g.rolling(90, min_periods=60).std()
    out["galaxy_trend"] = 100 * ndtr(zg.to_numpy())
    return out


def edge(rows: list[pd.DataFrame], col: str, invert: bool = False) -> dict:
    """rows: je Coin DataFrame mit t, r1 (Rendite der nächsten Kerze) und Score-Spalten."""
    a = pd.concat([x[["t", "r1", col]] for x in rows if col in x], ignore_index=True).dropna()
    pos = np.sign(a[col] - 50) * (-1 if invert else 1)
    a = a.assign(pr=pos * a["r1"])
    a = a[pos != 0]
    daily = a.groupby("t")["pr"].mean()
    yr = pd.to_datetime(daily.index, unit="ms").year
    by = daily.groupby(yr).mean() * 365 * 100
    t_stat = daily.mean() / daily.std() * np.sqrt(len(daily)) if len(daily) > 2 else np.nan
    return {"ann%": round(daily.mean() * 365 * 100, 1), "t": round(float(t_stat), 2), "hit%": round(float((a["pr"] > 0).mean() * 100), 1),
            "n_days": len(daily), "years": {int(k): round(v, 0) for k, v in by.items()}}


def main() -> None:
    now_ms = int(time.time() * 1000)
    coins = json.loads((RAW / "universe.json").read_text())
    fng_rows = json.loads((RAW / "fear_greed.json").read_text())
    fng = pd.Series({(r["t"] // 86_400_000) * 86_400_000: r["v"] for r in fng_rows})
    rows, frames_old, frames_new, skipped = [], {}, {}, []
    for coin in coins:
        df = B.load_candles(coin, TF, now_ms)
        if len(df) < 200:
            continue
        c, t = df["c"].to_numpy(), df["t"].to_numpy()
        r1 = np.r_[np.diff(np.log(c)), np.nan]  # Rendite der nächsten Kerze
        x = pd.DataFrame({"t": t, "r1": r1, "fng": B.fng_for_bars(t, fng)})
        d = social(coin, t, c)
        ok = d is not None and d["sent"].notna().sum() > 200
        if ok:
            # Symbol-Verwechslung ausschließen: LunarCrush-Preis muss zu unseren Kerzen passen
            fac = 1000 if coin.startswith("k") else 1
            ratio = (d["close"].astype(float) * fac / c).dropna()
            ok = len(ratio) > 100 and abs(ratio.tail(200).median() - 1) < 0.1 and (abs(ratio - 1) < 0.25).mean() > 0.8
        if ok:
            for k, v in sent_scores(d).items():
                x[k] = v
        else:
            skipped.append(coin)
        mom, momz = E.momentum(c, CFG)
        fund = B.funding_per_bar(coin, t, TF)
        x["pos_old"] = E.positioning(fund, {**CFG, "winsor": False})
        x["pos_new"] = E.positioning(fund, {**CFG, "winsor": True})
        rows.append(x)
        frames_old[coin] = E.crash_features(df, {**CFG, "crash_rel": False}, momz, x["fng"].to_numpy())
        frames_new[coin] = E.crash_features(df, {**CFG, "crash_rel": True}, momz, x["fng"].to_numpy())
    print("ohne Social-Historie:", skipped)
    print("\n== Sentiment (1D, long > 50, short < 50) ==")
    for col in ("fng", "coin_trend", "coin_contra", "inter_trend", "galaxy_trend"):
        print(f"{col:13s}", edge(rows, col))
    print("\n== Funding-Positionierung (1 Jahr Historie) ==")
    for col in ("pos_old", "pos_new"):
        print(f"{col:13s}", edge(rows, col))
    print("\n== Crash-Modell ==")
    for name, fr in (("alt", frames_old), ("neu", frames_new)):
        res = E.crash_walk_forward(fr, CFG)
        coef = res.pop("_coef")
        allp = []
        for coin, rr in res.items():
            f = fr[coin]
            m = ~np.isnan(rr["p"]) & f["label"].notna().to_numpy()
            allp.append(pd.DataFrame({"t": f["t"].to_numpy()[m], "p": rr["p"][m], "y": f["label"].to_numpy()[m], "coin": coin,
                                      "fwd": (np.log(pd.Series(B.load_candles(coin, TF, now_ms)["c"]).shift(-14) /
                                                     B.load_candles(coin, TF, now_ms)["c"])).to_numpy()[m]}))
        a = pd.concat(allp)
        top = a["p"] >= a.groupby("t")["p"].transform(lambda s: s.quantile(0.8))
        last = {coin: round(float(rr["p"][~np.isnan(rr["p"])][-1]) * 100, 1) for coin, rr in res.items() if (~np.isnan(rr["p"])).any()}
        print(f"{name}: AUC {roc_auc_score(a['y'], a['p']):.3f}  Basisrate {a['y'].mean() * 100:.1f} %  "
              f"14T-Rendite oberstes Quintil {a.loc[top, 'fwd'].mean() * 100:.2f} % vs. Rest {a.loc[~top, 'fwd'].mean() * 100:.2f} %  "
              f"PAXG {last.get('PAXG')} %  BTC {last.get('BTC')} %  ETH {last.get('ETH')} %")
        for x, coin in zip(rows, [k for k in frames_old]):
            x[f"crash_{name}"] = res[coin]["score"] if coin in res else np.nan
        print(f"   als Konsens-Signal (invertiert):", edge(rows, f"crash_{name}", invert=True))


if __name__ == "__main__":
    main()
