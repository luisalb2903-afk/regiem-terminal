"""Rechnet alle Modelle für alle Coins (1D + 4H) und schreibt die JSON-Dateien für die Web-App.

Aufruf: python -m models.build
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from collector import sources as S
from . import engine as E

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "data"
BAR_MS = {"1d": 86_400_000, "4h": 14_400_000}
MODELS = ["sent", "mom", "crash", "hmm", "atr", "msar", "pos"]


def sig6(x: float) -> float:
    return float(f"{x:.6g}")


def ints(a: np.ndarray) -> list:
    return [None if not np.isfinite(v) else int(round(v)) for v in a]


def load_candles(coin: str, tf: str, now_ms: int) -> pd.DataFrame:
    df = pd.DataFrame(json.loads((S.RAW / "candles" / f"{coin}_{tf}.json").read_text()))
    df = df[df["t"] + BAR_MS[tf] <= now_ms].drop_duplicates("t").sort_values("t").reset_index(drop=True)
    return df


def funding_per_bar(coin: str, t_open: np.ndarray, tf: str) -> np.ndarray:
    p = S.RAW / "funding" / f"{coin}.json"
    out = np.full(len(t_open), np.nan)
    if not p.exists():
        return out
    try:
        f = pd.DataFrame(json.loads(p.read_text()))
    except (json.JSONDecodeError, OSError):
        return out
    if f.empty:
        return out
    bar = BAR_MS[tf]
    # Funding um hh:00 gehört zur Stunde davor -> Kerze, die diese Stunde enthält
    f["bar"] = ((f["t"] - 1) // bar) * bar
    g = f.groupby("bar")["f"].agg(["sum", "count"])
    full = g[g["count"] >= (bar // 3_600_000) * 0.75]
    m = pd.Series(full["sum"])
    s = pd.Series(t_open).map(m)
    return s.to_numpy(dtype=float)


def fng_for_bars(t_open: np.ndarray, fng: pd.Series) -> np.ndarray:
    day = (t_open // 86_400_000) * 86_400_000
    s = pd.Series(day).map(fng)
    return s.ffill(limit=3).to_numpy(dtype=float)


def main() -> None:
    t_start = time.time()
    now_ms = int(time.time() * 1000)
    OUT.mkdir(parents=True, exist_ok=True)
    coins = json.loads((S.RAW / "universe.json").read_text())
    ctx = json.loads((S.RAW / "hl_context.json").read_text())
    ctx_by = {r["coin"]: r for r in ctx["rows"]}
    fng_rows = json.loads((S.RAW / "fear_greed.json").read_text())
    fng = pd.Series({(r["t"] // 86_400_000) * 86_400_000: r["v"] for r in fng_rows})

    summary = {"generated": now_ms, "ctx_ts": ctx["ts"], "fng": fng_rows[-1], "coins": [], "crash_coef": {}}
    per = {tf: {} for tf in BAR_MS}

    for tf, cfg in E.TF.items():
        crash_frames = {}
        for coin in coins:
            df = load_candles(coin, tf, now_ms)
            if len(df) < 40:
                continue
            c, h, l = df["c"].to_numpy(), df["h"].to_numpy(), df["l"].to_numpy()
            t = df["t"].to_numpy()
            mom, momz = E.momentum(c, cfg)
            fng_b = fng_for_bars(t, fng)
            fund = funding_per_bar(coin, t, tf)
            res = {
                "sent": fng_b,
                "mom": mom,
                "hmm": E.hmm_bull_prob(c, cfg),
                "atr": E.atr_flux(h, l),
                "msar": E.msar_bull_prob(c, cfg),
                "pos": E.positioning(fund, cfg),
            }
            per[tf][coin] = {"df": df, "res": res, "fund": fund}
            crash_frames[coin] = E.crash_features(df, cfg, momz, fng_b)
            print(f"{tf} {coin:9s} {len(df):5d} Kerzen  {time.time()-t_start:6.1f}s", flush=True)
        cr = E.crash_walk_forward(crash_frames, cfg)
        summary["crash_coef"][tf] = cr.pop("_coef")
        for coin, v in cr.items():
            per[tf][coin]["res"]["crash"] = v["score"]
            per[tf][coin]["crash"] = v

    for coin in coins:
        cx = ctx_by.get(coin, {})
        entry = {"coin": coin, "px": cx.get("markPx"), "prev": cx.get("prevDayPx"), "oi": cx.get("oiUsd"),
                 "vol": cx.get("volUsd24h"), "fund": cx.get("funding"), "prem": cx.get("premium"),
                 "lev": cx.get("maxLeverage")}
        for tf in BAR_MS:
            if coin not in per[tf]:
                continue
            d = per[tf][coin]
            df, res, fund = d["df"], d["res"], d["fund"]
            cr = d.get("crash", {})
            fin = fund[np.isfinite(fund)]
            payload = {
                "coin": coin, "tf": tf,
                "t": (df["t"] // 1000).astype(int).tolist(),
                "c": [sig6(v) for v in df["c"]],
                "f": [None if not np.isfinite(v) else int(round(v * 1e7)) for v in fund],
                "fmean": float(fin.mean() / (BAR_MS[tf] // 3_600_000)) if len(fin) else E.HL_BASE_FUNDING,
                "m": {k: ints(res[k]) for k in MODELS if k in res},
                "src_binance_until": int(df.loc[df.get("src") == "binance", "t"].max() // 1000) if "src" in df and (df.get("src") == "binance").any() else None,
            }
            last = {}
            for k in MODELS:
                arr = res.get(k)
                if arr is not None and len(arr) and np.isfinite(arr[-1]):
                    last[k] = int(round(arr[-1]))
            p_last = cr.get("p", np.array([np.nan]))[-1] if cr else np.nan
            info = {"t": int(df["t"].iloc[-1] // 1000), "c": sig6(df["c"].iloc[-1]), "m": last, "n": len(df),
                    "crash_p": None if not np.isfinite(p_last) else round(float(p_last), 4),
                    "crash_base": None if not cr or not np.isfinite(cr["base"][-1]) else round(float(cr["base"][-1]), 4),
                    "crash_thr": None if not cr or not np.isfinite(cr["thr"][-1]) else round(float(cr["thr"][-1]), 4)}
            payload["info"] = info
            entry[tf] = info
            (OUT / f"{coin}_{tf}.json").write_text(json.dumps(payload, separators=(",", ":")))
        summary["coins"].append(entry)

    (OUT / "summary.json").write_text(json.dumps(summary, separators=(",", ":")))
    print(f"fertig in {time.time()-t_start:.0f}s", flush=True)


if __name__ == "__main__":
    main()
