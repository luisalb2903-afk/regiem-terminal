"""4H-Historie für die Forschung: Binance-Spot-Kerzen vor den Hyperliquid-Beginn setzen (wie beim Tageschart).

Legt research/cache/data4h/raw an (Kerzen 4H verlängert, alles andere verlinkt) und baut daraus das 4H-Panel.
Aufruf: python -m research.binance4h
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from collector import sources as S
from collector.fetch_all import splice
from config import RAW

DST = Path(__file__).resolve().parent / "cache" / "data4h"


def binance_4h(symbol: str) -> list[dict]:
    out, start = [], 1_514_764_800_000  # 2018
    while True:
        r = S._session.get(f"{S.BINANCE}/klines", params={"symbol": symbol, "interval": "4h", "startTime": start, "limit": 1000}, timeout=30)
        r.raise_for_status()
        ks = r.json()
        if not ks:
            break
        out += [{"t": int(k[0]), "o": float(k[1]), "h": float(k[2]), "l": float(k[3]), "c": float(k[4]), "v": float(k[5])} for k in ks]
        if len(ks) < 1000:
            break
        start = ks[-1][0] + 1
        time.sleep(0.15)
    return out


def main() -> None:
    raw = DST / "raw"
    (raw / "candles").mkdir(parents=True, exist_ok=True)
    for name in os.listdir(RAW):  # alles außer den Kerzen verlinken
        if name != "candles" and not (raw / name).exists():
            (raw / name).symlink_to(RAW / name)
    coins = json.loads((RAW / "universe.json").read_text())
    bsyms = S.binance_symbols()
    for coin in coins:
        d1 = RAW / "candles" / f"{coin}_1d.json"
        if d1.exists() and not (raw / "candles" / f"{coin}_1d.json").exists():
            (raw / "candles" / f"{coin}_1d.json").symlink_to(d1)
        hl = json.loads((RAW / "candles" / f"{coin}_4h.json").read_text())
        sym, fac = S.binance_symbol_for(coin)
        bn = binance_4h(sym) if sym in bsyms else []
        sp = splice(hl, bn, fac)
        (raw / "candles" / f"{coin}_4h.json").write_text(json.dumps(sp))
        print(f"{coin:9s} HL {len(hl):5d}  Binance {len(bn):5d}  zusammen {len(sp):5d}", flush=True)
    # Panel mit dieser Datenbasis bauen (eigener Prozess, damit config.RAW auf die Kopie zeigt)
    env = {**os.environ, "DATA_DIR": str(DST), "OUT_DIR": str(DST / "out")}
    code = ("from research import panel as p; p.CACHE = p.CACHE; P = p.build_panel(tfs=('4h',));"
            "import shutil; shutil.move(str(p.CACHE / 'panel_4h.pkl'), str(p.CACHE / 'panel_4h_long.pkl'))")
    subprocess.run([sys.executable, "-c", code], env=env, check=True, cwd=Path(__file__).resolve().parent.parent)


if __name__ == "__main__":
    main()
