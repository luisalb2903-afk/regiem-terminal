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
from config import OUT, RAW
from . import consensus as K
from . import engine as E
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


_SOCIAL: dict[str, pd.Series | None] = {}


def social_daily(coin: str, c_daily: pd.Series | None = None) -> pd.Series | None:
    """Tägliche Social-Aufmerksamkeit (0–100) aus der LunarCrush-Historie; None bei fehlenden Daten oder Symbol-Verwechslung."""
    if coin in _SOCIAL:
        return _SOCIAL[coin]
    p = RAW / "lunarcrush" / "ts" / f"{coin}.json"
    res = None
    try:
        d = pd.DataFrame(json.loads(p.read_text())) if p.exists() else None
    except (OSError, json.JSONDecodeError):
        d = None
    if d is not None and len(d) > 120 and "inter" in d:
        d = d.drop_duplicates("t").sort_values("t")
        d["t"] = d["t"].astype("int64") * 1000
        ok = True
        if c_daily is not None and "close" in d:
            fac = 1000 if coin.startswith("k") and coin[1:].isupper() else 1
            ratio = (d.set_index("t")["close"].astype(float) * fac / c_daily).dropna()
            ok = len(ratio) > 60 and abs(ratio.tail(200).median() - 1) < 0.1 and (abs(ratio - 1) < 0.25).mean() > 0.8
        if ok:
            res = pd.Series(E.social_trend(d["inter"].astype(float).to_numpy()), index=d["t"].to_numpy())
    _SOCIAL[coin] = res
    return res


def sentiment_for(coin: str, tf: str, t_open: np.ndarray, fng_b: np.ndarray, c_daily: pd.Series | None) -> np.ndarray:
    """Social-Aufmerksamkeit je Coin; ohne Social-Daten der marktweite Fear & Greed Index.
    1D: Wert des Tages (bekannt am Kerzenschluss). 4H: Wert des Vortags (der laufende Tag ist noch nicht abgeschlossen)."""
    sd = social_daily(coin, c_daily)
    if sd is None:
        return fng_b
    day = (t_open // 86_400_000) * 86_400_000
    if tf != "1d":
        day = day - 86_400_000
    v = pd.Series(day).map(sd).ffill(limit=2 if tf == "1d" else 12).to_numpy(dtype=float)
    return np.where(np.isnan(v), fng_b, v)


def derivs_for(coin: str, tf: str, t_open: np.ndarray) -> dict:
    """Aggregierte Derivate (alle Börsen) passend zu den Kerzen; leer, wenn keine Coinalyze-Daten."""
    p = RAW / "coinalyze" / "agg" / f"{coin}_{tf}.json"
    if not p.exists():
        return {}
    try:
        rows = {int(r["t"]) * 1000: r for r in json.loads(p.read_text())}
    except (OSError, json.JSONDecodeError):
        return {}
    def col(k):
        return np.array([rows[t][k] if t in rows and rows[t].get(k) is not None else np.nan for t in t_open], dtype=float)
    out = {"oi": col("oi"), "liq_l": col("liq_l"), "liq_s": col("liq_s"), "lsr": col("lsr")}
    # Taker-Kauf/Verkauf über alle großen Börsen (CoinGlass), Grundlage für Kaufdruck und CVD
    tp = RAW / "coinglass" / f"taker_{tf}.json"
    if tp.exists():
        try:
            tk = json.loads(tp.read_text()).get(coin, {})
        except (OSError, json.JSONDecodeError):
            tk = {}
        if tk:
            tk = {int(k): v for k, v in tk.items()}
            out["tbuy"] = np.array([tk[t][0] if t in tk else np.nan for t in t_open], dtype=float)
            out["tsell"] = np.array([tk[t][1] if t in tk else np.nan for t in t_open], dtype=float)
    return out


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
    per, summary["crash_coef"] = compute_models(coins, fng, now_ms, t_start)
    write_outputs(coins, per, summary, ctx_by, t_start)


def compute_models(coins: list[str], fng: pd.Series, now_ms: int, t_start: float | None = None,
                   tfs: tuple[str, ...] = ("1d", "4h"), verbose: bool = True) -> tuple[dict, dict]:
    """Alle Modelle für alle Coins; dieselbe Funktion nutzt die Forschung (research/), damit live und Test identisch rechnen."""
    t_start = t_start or time.time()
    per = {tf: {} for tf in BAR_MS}
    coefs = {}
    daily_close = {}
    for coin in coins:  # Tagesschlüsse für die Symbol-Prüfung der Social-Daten (auch wenn nur 4H gerechnet wird)
        try:
            d1 = load_candles(coin, "1d", now_ms)
            daily_close[coin] = pd.Series(d1["c"].to_numpy(), index=d1["t"].to_numpy())
        except (OSError, KeyError, ValueError):
            pass
    for tf, cfg in E.TF.items():
        if tf not in tfs:
            continue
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
                "sent": sentiment_for(coin, tf, t, fng_b, daily_close.get(coin)),
                "mom": mom,
                "hmm": E.hmm_bull_prob(c, cfg),
                "atr": E.atr_flux(h, l),
                "msar": E.msar_bull_prob(c, cfg),
                "pos": E.positioning(fund, cfg),
            }
            per[tf][coin] = {"df": df, "res": res, "fund": fund, "dv": derivs_for(coin, tf, t)}
            crash_frames[coin] = E.crash_features(df, cfg, momz, fng_b)
            if verbose:
                print(f"{tf} {coin:9s} {len(df):5d} Kerzen  {time.time()-t_start:6.1f}s", flush=True)
        cr = E.crash_walk_forward(crash_frames, cfg)
        coefs[tf] = cr.pop("_coef")
        for coin, v in cr.items():
            per[tf][coin]["res"]["crash"] = v["score"]
            per[tf][coin]["crash"] = v
    return per, coefs


def write_outputs(coins: list[str], per: dict, summary: dict, ctx_by: dict, t_start: float) -> None:
    for coin in coins:
        cx = ctx_by.get(coin, {})
        entry = {"coin": coin, "px": cx.get("markPx"), "prev": cx.get("prevDayPx"), "oi": cx.get("oiUsd"),
                 "vol": cx.get("volUsd24h"), "fund": cx.get("funding"), "prem": cx.get("premium"),
                 "lev": cx.get("maxLeverage")}
        for tf in BAR_MS:
            if coin not in per[tf]:
                continue
            d = per[tf][coin]
            df, res, fund, dv = d["df"], d["res"], d["fund"], d.get("dv") or {}
            cr = d.get("crash", {})
            fin = fund[np.isfinite(fund)]
            ks = K.score({k: res[k] for k in MODELS if k in res})
            kr = K.regime(ks, tf)
            # 4H: Modelle laufen über die ganze (verlängerte) Historie, ausgeliefert werden die letzten 6000 Kerzen (~2,7 Jahre)
            keep = slice(-6000, None) if tf == "4h" else slice(None)
            payload = {
                "coin": coin, "tf": tf,
                "t": (df["t"] // 1000).astype(int).tolist()[keep],
                "c": [sig6(v) for v in df["c"]][keep],
                "f": [None if not np.isfinite(v) else int(round(v * 1e7)) for v in fund][keep],
                "fmean": float(fin.mean() / (BAR_MS[tf] // 3_600_000)) if len(fin) else E.HL_BASE_FUNDING,
                "m": {k: ints(res[k])[keep] for k in MODELS if k in res},
                "k": ints(ks)[keep],
                "r": ints(kr)[keep],
                "dv": {k: [None if not np.isfinite(v) else (round(v, 3) if k == "lsr" else int(round(v))) for v in arr][keep] for k, arr in dv.items()},
                "src_binance_until": int(df.loc[df.get("src") == "binance", "t"].max() // 1000) if "src" in df and (df.get("src") == "binance").any() else None,
            }
            last = {}
            for k in MODELS:
                arr = res.get(k)
                if arr is not None and len(arr) and np.isfinite(arr[-1]):
                    last[k] = int(round(arr[-1]))
            p_last = cr.get("p", np.array([np.nan]))[-1] if cr else np.nan
            info = {"t": int(df["t"].iloc[-1] // 1000), "c": sig6(df["c"].iloc[-1]), "m": last, "n": len(df),
                    "kons": None if not np.isfinite(ks[-1]) else round(float(ks[-1]), 1),
                    "reg": None if not np.isfinite(kr[-1]) else int(kr[-1]),
                    "crash_p": None if not np.isfinite(p_last) else round(float(p_last), 4),
                    "crash_base": None if not cr or not np.isfinite(cr["base"][-1]) else round(float(cr["base"][-1]), 4),
                    "crash_thr": None if not cr or not np.isfinite(cr["thr"][-1]) else round(float(cr["thr"][-1]), 4)}
            if dv and len(dv["oi"]) >= 2:
                oi, ll, ls, lr = dv["oi"], dv["liq_l"], dv["liq_s"], dv["lsr"]
                fv = lambda a, i=-1, nd=0: None if len(a) < -i or not np.isfinite(a[i]) else (round(float(a[i]), nd) if nd else round(float(a[i])))
                win = 6 if tf == "4h" else 1  # 24 Stunden
                info["dv"] = {"oi": fv(oi),
                              "oi_chg": float(oi[-1] / oi[-2] - 1) if np.isfinite(oi[-1]) and np.isfinite(oi[-2]) and oi[-2] > 0 else None,
                              "liq_l": fv(ll), "liq_s": fv(ls), "liq_l_prev": fv(ll, -2), "liq_s_prev": fv(ls, -2),
                              "liq24_l": round(float(np.nansum(ll[-win:]))), "liq24_s": round(float(np.nansum(ls[-win:]))),
                              "lsr": fv(lr, -1, 3)}
                if "tbuy" in dv:
                    tb, tsl = dv["tbuy"], dv["tsell"]
                    sb, ss = np.nansum(tb[-win:]), np.nansum(tsl[-win:])
                    info["dv"]["taker_buy"] = round(float(sb / (sb + ss)), 4) if sb + ss > 0 else None
            payload["info"] = info
            entry[tf] = info
            (OUT / f"{coin}_{tf}.json").write_text(json.dumps(payload, separators=(",", ":")))
        summary["coins"].append(entry)

    (OUT / "summary.json").write_text(json.dumps(summary, separators=(",", ":")))
    print(f"fertig in {time.time()-t_start:.0f}s", flush=True)


if __name__ == "__main__":
    main()
