"""Alle Modelle und der Konsens im selben Maßstab (1D, Signal am Schluss, Position ab nächster Kerze), mit und ohne Kosten."""
import json, time
import numpy as np, pandas as pd
from config import RAW
from models import build as B, engine as E
from research.eval_models import social, sent_scores
CFG = E.TF["1d"]; now = int(time.time() * 1000); COST = 0.00065
coins = json.loads((RAW / "universe.json").read_text())
fng_rows = json.loads((RAW / "fear_greed.json").read_text())
fng = pd.Series({(r["t"] // 86_400_000) * 86_400_000: r["v"] for r in fng_rows})
rows, fo, fn = {}, {}, {}
for coin in coins:
    df = B.load_candles(coin, "1d", now)
    if len(df) < 200: continue
    c, h, l, t = df.c.to_numpy(), df.h.to_numpy(), df.l.to_numpy(), df.t.to_numpy()
    mom, momz = E.momentum(c, CFG); fb = B.fng_for_bars(t, fng); fund = B.funding_per_bar(coin, t, "1d")
    x = pd.DataFrame({"t": t, "r1": np.r_[np.diff(np.log(c)), np.nan], "fng": fb, "mom": mom, "hmm": E.hmm_bull_prob(c, CFG),
                      "atr": E.atr_flux(h, l), "msar": E.msar_bull_prob(c, CFG),
                      "pos_old": E.positioning(fund, {**CFG, "winsor": False}), "pos_new": E.positioning(fund, CFG)})
    d = social(coin, t, c)
    x["social"] = np.nan
    if d is not None and d["sent"].notna().sum() > 200:
        fac = 1000 if coin.startswith("k") else 1
        ratio = (d["close"].astype(float) * fac / c).dropna()
        if len(ratio) > 100 and abs(ratio.tail(200).median() - 1) < 0.1 and (abs(ratio - 1) < 0.25).mean() > 0.8:
            x["social"] = sent_scores(d)["inter_trend"]
    x["sent_new"] = x["social"].fillna(x["fng"])
    rows[coin] = x
    fo[coin] = E.crash_features(df, {**CFG, "crash_rel": False}, momz, fb)
    fn[coin] = E.crash_features(df, CFG, momz, fb)
for name, fr in (("crash_old", fo), ("crash_new", fn)):
    res = E.crash_walk_forward(fr, CFG); res.pop("_coef")
    for coin in rows: rows[coin][name] = res[coin]["score"] if coin in res else np.nan

def stats(sig):
    """sig: dict coin -> Position (-1/0/1) je Kerze."""
    parts = []
    for coin, x in rows.items():
        p = pd.Series(sig[coin]).fillna(0).to_numpy()
        turn = np.abs(np.diff(np.r_[0, p]))
        parts.append(pd.DataFrame({"t": x.t, "g": p * x.r1, "n": p * x.r1 - turn * COST, "act": p != 0}))
    a = pd.concat(parts).dropna(); a = a[a.act]
    d = a.groupby("t")[["g", "n"]].mean()
    yr = pd.to_datetime(d.index, unit="ms").year
    pos_years = int((d.groupby(yr)["n"].mean() > 0).sum()); ny = d.groupby(yr).ngroups
    tt = d.n.mean() / d.n.std() * np.sqrt(len(d))
    return f"brutto {d.g.mean()*365*100:6.1f} %  netto {d.n.mean()*365*100:6.1f} % p.a.  t {tt:5.2f}  Jahre positiv {pos_years}/{ny}"

def model_sig(col, inv=False):
    return {k: np.sign(x[col] - 50).to_numpy() * (-1 if inv else 1) for k, x in rows.items()}

print("== Einzelmodelle (long > 50, short < 50), 1D, Kosten 0,065 % je Seite ==")
for col, inv in (("fng", 0), ("sent_new", 0), ("mom", 0), ("hmm", 0), ("atr", 0), ("msar", 0), ("pos_old", 0), ("pos_new", 0), ("crash_old", 1), ("crash_new", 1)):
    print(f"{col:10s}", stats(model_sig(col, inv)))

def consensus(cols):
    out = {}
    for k, x in rows.items():
        votes = []
        for col in cols:
            v = x[col].to_numpy()
            votes.append(np.where(np.isnan(v), np.nan, (v < 50) if col.startswith("crash") else (v > 50)))
        V = np.vstack(votes); n = np.sum(~np.isnan(V), axis=0); kk = np.nansum(V, axis=0)
        s = np.where(n < 3, 0, np.where(kk >= n - n // 3, 1, np.where(kk <= n // 3, -1, 0)))
        out[k] = s
    return out

print("\n== Konsens ==")
old = ["fng", "mom", "crash_old", "hmm", "atr", "msar", "pos_old"]
print("bisher              ", stats(consensus(old)))
print("neu (alle Änderungen)", stats(consensus(["sent_new", "mom", "crash_new", "hmm", "atr", "msar", "pos_new"])))
print("neu ohne Crash-Stimme", stats(consensus(["sent_new", "mom", "hmm", "atr", "msar", "pos_new"])))
print("nur Sentiment neu    ", stats(consensus(["sent_new", "mom", "crash_old", "hmm", "atr", "msar", "pos_old"])))
