"""Forschungs-Panel: alle Modellwerte aller Coins in einer Tabelle, exakt wie live berechnet (models.build.compute_models).

Spalten: coin, t (ms, Kerzenbeginn), c, Modellwerte, r1 (Log-Rendite der nächsten Kerze), sig (Schwankung je Kerze, rückblickend),
rH (Log-Rendite über die nächsten H Kerzen, für Trefferquoten wie im Terminal).
Aufruf: python -m research.panel   (legt research/cache/panel_1d.pkl und panel_4h.pkl an)
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from config import RAW
from models import build as B

CACHE = Path(__file__).resolve().parent / "cache"
MODELS = ["sent", "mom", "crash", "hmm", "atr", "msar", "pos"]
BPD = {"1d": 1, "4h": 6}
H = {"1d": 7, "4h": 6}  # Horizont der Trefferquote wie im Terminal (sigStats)
DEV_END = pd.Timestamp("2024-01-01", tz="UTC").value // 10**6  # bis hierhin wird entwickelt, danach gesperrt


def build_panel(tfs=("1d", "4h")) -> dict[str, pd.DataFrame]:
    now = int(time.time() * 1000)
    coins = json.loads((RAW / "universe.json").read_text())
    fng_rows = json.loads((RAW / "fear_greed.json").read_text())
    fng = pd.Series({(r["t"] // 86_400_000) * 86_400_000: r["v"] for r in fng_rows})
    per, _ = B.compute_models(coins, fng, now, tfs=tfs, verbose=False)
    out = {}
    for tf in tfs:
        rows = []
        for coin, d in per[tf].items():
            df, res = d["df"], d["res"]
            x = pd.DataFrame({"coin": coin, "t": df["t"].to_numpy(), "c": df["c"].to_numpy(), "h": df["h"].to_numpy(),
                              "l": df["l"].to_numpy(), "v": df["v"].to_numpy() if "v" in df else np.nan})
            for k in MODELS:
                x[k] = res[k] if k in res else np.nan
            lc = np.log(x["c"])
            x["r1"] = lc.shift(-1) - lc
            x["rH"] = lc.shift(-H[tf]) - lc
            x["sig"] = (lc - lc.shift(1)).rolling(30 * BPD[tf], min_periods=10 * BPD[tf]).std()
            rows.append(x)
        P = pd.concat(rows, ignore_index=True)
        CACHE.mkdir(exist_ok=True)
        P.to_pickle(CACHE / f"panel_{tf}.pkl")
        out[tf] = P
        print(tf, len(P), "Zeilen,", P["coin"].nunique(), "Coins")
    return out


def load(tf: str) -> pd.DataFrame:
    return pd.read_pickle(CACHE / f"panel_{tf}.pkl")


if __name__ == "__main__":
    build_panel()
