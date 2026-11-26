"""Makro, Geopolitik und Marktstruktur – alles ohne API-Schlüssel.

Quellen: Polymarket (Wahrscheinlichkeiten), Deribit (implizite Volatilität, Put/Call), DefiLlama (Stablecoins),
OKX (Long/Short-Verhältnis, Taker-Volumen), FRED (Dollar, Zinsen, VIX, Öl, Kreditrisiko, Liquidität),
GPR-Index von Caldara & Iacoviello (geopolitisches Risiko, täglich), IMF PortWatch (Schiffe durch Meerengen).
Aufruf: python -m collector.macro
"""
from __future__ import annotations

import csv
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

from config import OUT, RAW
from collector.status import mark

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (RegimeTerminal)"


def http_get(url: str, params: dict | None = None, timeout: int = 40, binary: bool = False, tries: int = 3):
    """GET mit Wiederholung; fällt bei Proxy-Problemen auf curl zurück (HTTP_PREFER_CURL=1: curl zuerst)."""
    last = None
    if os.environ.get("HTTP_PREFER_CURL"):
        try:
            full = requests.Request("GET", url, params=params).prepare().url
            out = subprocess.run(["curl", "-sfL", "-m", str(timeout), full], capture_output=True, timeout=timeout + 5)
            if out.returncode == 0 and out.stdout:
                return out.stdout if binary else out.stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError) as e:
            last = e
    for attempt in range(tries):
        try:
            r = S.get(url, params=params, timeout=timeout)
            r.raise_for_status()
            return r.content if binary else r.text
        except requests.exceptions.ProxyError as e:
            last = e
            break  # Proxy lässt Python-Anfragen nicht durch: direkt curl versuchen
        except requests.RequestException as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    try:
        full = requests.Request("GET", url, params=params).prepare().url
        out = subprocess.run(["curl", "-sfL", "-m", str(timeout), full], capture_output=True, timeout=timeout + 5)
        if out.returncode == 0 and out.stdout:
            return out.stdout if binary else out.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        pass
    # Schlüssel nie in Fehlermeldungen (landen in status.json)
    msg = re.sub(r"(api_key=|apikey=|key=)[^&\s)']+", r"\1***", f"Abruf fehlgeschlagen: {url} ({last})")
    raise RuntimeError(msg)


def jget(url, params=None, timeout=40):
    return json.loads(http_get(url, params, timeout))


# ------------------------------------------------------------------ Polymarket
PM_GROUPS = [
    ("Fed & Zinsen", "fed", 2, None),
    ("Inflation USA", "inflation", 1, re.compile(r"\bUS\b|United States", re.I)),
    ("Geopolitik", "geopolitics", 5, re.compile(r"iran|israel|russia|ukraine|putin|china|taiwan|blockade|war|ceasefire|invade|strike|nuclear|venezuela|korea", re.I)),
    ("Zölle & Handel", "tariffs", 2, re.compile(r"china|U\.S\.|US-", re.I)),
    ("Bitcoin", "bitcoin", 2, re.compile(r"(in (january|february|march|april|may|june|july|august|september|october|november|december)\?)|in 20\d\d\?", re.I)),
]


def polymarket() -> list[dict]:
    out = []
    for label, tag, n, rx in PM_GROUPS:
        ev = jget("https://gamma-api.polymarket.com/events",
                  {"closed": "false", "limit": 30, "order": "volume24hr", "ascending": "false", "tag_slug": tag})
        picked = 0
        for e in ev:
            if rx and not rx.search(e.get("title", "")):
                continue
            if label == "Geopolitik" and re.search(r"prime minister|election|leader|president of", e.get("title", ""), re.I):
                continue
            rows = []
            for m in e.get("markets", []):
                if m.get("closed") or not m.get("active", True):
                    continue
                try:
                    yes = float(json.loads(m.get("outcomePrices") or "[]")[0])
                except (ValueError, IndexError, TypeError):
                    continue
                rows.append({"label": m.get("groupItemTitle") or m.get("question") or "", "p": round(yes, 4)})
            if not rows:
                continue
            rows.sort(key=lambda r: -r["p"])
            out.append({"group": label, "title": e.get("title", ""), "end": e.get("endDate"),
                        "vol24": round(float(e.get("volume24hr") or 0)), "url": f"https://polymarket.com/event/{e.get('slug', '')}",
                        "outcomes": rows[:4] if len(rows) > 1 else rows})
            picked += 1
            if picked >= n:
                break
    return out


# ------------------------------------------------------------------ Deribit
def deribit() -> dict:
    now = int(time.time() * 1000)
    res = {}
    for cur in ("BTC", "ETH"):
        d = jget("https://www.deribit.com/api/v2/public/get_volatility_index_data",
                 {"currency": cur, "start_timestamp": now - 120 * 86_400_000, "end_timestamp": now, "resolution": "1D"})["result"]["data"]
        closes = [row[4] for row in d]
        book = jget("https://www.deribit.com/api/v2/public/get_book_summary_by_currency", {"currency": cur, "kind": "option"})["result"]
        puts = sum(x["open_interest"] for x in book if x["instrument_name"].endswith("-P"))
        calls = sum(x["open_interest"] for x in book if x["instrument_name"].endswith("-C"))
        res[cur] = {"dvol": closes[-1], "dvol_7d": closes[-8] if len(closes) > 8 else None, "dvol_30d": closes[-31] if len(closes) > 31 else None,
                    "dvol_series": [round(x, 2) for x in closes[-90:]], "pc_oi": round(puts / calls, 3) if calls else None}
    return res


# ------------------------------------------------------------------ DefiLlama
def stablecoins() -> dict:
    rows = jget("https://stablecoins.llama.fi/stablecoincharts/all")
    s = [(int(r["date"]), float(r["totalCirculatingUSD"].get("peggedUSD", 0))) for r in rows if r.get("totalCirculatingUSD")]
    s.sort()
    v = [x[1] for x in s]
    return {"mcap": v[-1], "chg7": v[-1] / v[-8] - 1, "chg30": v[-1] / v[-31] - 1, "series": [round(x / 1e9, 2) for x in v[-90:]]}


# ------------------------------------------------------------------ OKX
def okx() -> dict:
    res = {}
    for cur in ("BTC", "ETH"):
        ls = jget("https://www.okx.com/api/v5/rubik/stat/contracts/long-short-account-ratio", {"ccy": cur, "period": "1D"})["data"]
        tv = jget("https://www.okx.com/api/v5/rubik/stat/taker-volume", {"ccy": cur, "instType": "CONTRACTS", "period": "1D"})["data"]
        lsv = [float(x[1]) for x in ls][::-1]
        buy = [float(x[2]) for x in tv][::-1]
        sell = [float(x[1]) for x in tv][::-1]
        # OKX liefert [ts, sellVol, buyVol]
        res[cur] = {"ls_ratio": lsv[-1], "ls_30d_avg": float(np.mean(lsv[-30:])), "taker_buy_share": buy[-1] / (buy[-1] + sell[-1]) if buy and sell else None}
    return res


# ------------------------------------------------------------------ FRED
FRED = {
    "dxy": ("DTWEXBGS", "US-Dollar (breit)", ""),
    "us10y": ("DGS10", "US-Rendite 10 J.", "%"),
    "us2y": ("DGS2", "US-Rendite 2 J.", "%"),
    "vix": ("VIXCLS", "VIX", ""),
    "brent": ("DCOILBRENTEU", "Brent-Öl", "$"),
    "hy": ("BAMLH0A0HYM2", "High-Yield-Spread", "%"),
    "be10": ("T10YIE", "Inflationserwartung 10 J.", "%"),
    "spx": ("SP500", "S&P 500", ""),
    "walcl": ("WALCL", "Fed-Bilanz", "Mio. $"),
    "rrp": ("RRPONTSYD", "Reverse Repo", "Mrd. $"),
    "tga": ("WTREGEN", "US-Treasury-Konto", "Mio. $"),
}


def _fred_series(sid: str, start: str) -> list[tuple[str, float]]:
    """Offizielle FRED-API mit FRED_API_KEY (zuverlässig von Servern aus), sonst der CSV-Export der Website."""
    key = os.environ.get("FRED_API_KEY")
    if key:
        key = key.strip().strip('"').strip("'")
        try:
            r = S.get("https://api.stlouisfed.org/fred/series/observations", timeout=20,
                      params={"series_id": sid, "api_key": key, "file_type": "json", "observation_start": start})
        except requests.RequestException as e:
            raise RuntimeError(f"FRED-API nicht erreichbar: {type(e).__name__}") from None
        if r.status_code != 200:
            try:
                why = r.json().get("error_message", "")
            except ValueError:
                why = r.text[:80]
            raise RuntimeError(f"FRED-API HTTP {r.status_code}: {why[:120]}")
        j = r.json()
        return [(o["date"], float(o["value"])) for o in j.get("observations", []) if o.get("value") not in (None, "", ".")]
    txt = http_get("https://fred.stlouisfed.org/graph/fredgraph.csv", {"id": sid, "cosd": start}, timeout=12, tries=1)
    return [(r[0], float(r[1])) for r in csv.reader(io.StringIO(txt)) if len(r) == 2 and r[1] not in ("", ".") and r[0][:2] == "20"]


def fred() -> dict:
    start = (datetime.now(timezone.utc) - timedelta(days=400)).strftime("%Y-%m-%d")
    res, errs = {}, []
    with ThreadPoolExecutor(max_workers=4) as ex:  # parallel, damit eine langsame Reihe nicht alles aufhält
        futs = {key: ex.submit(_fred_series, sid, start) for key, (sid, _, _) in FRED.items()}
    for key, (sid, name, unit) in FRED.items():
        try:
            rows = futs[key].result()
        except Exception as e:
            errs.append(f"{sid}: {str(e)[:150]}")
            continue
        if len(rows) < 5:
            continue
        d = pd.Series({pd.Timestamp(a): b for a, b in rows}).sort_index()
        last_t = d.index[-1]
        prev = d[d.index <= last_t - pd.Timedelta(days=30)]
        res[key] = {"name": name, "unit": unit, "v": float(d.iloc[-1]), "date": last_t.strftime("%Y-%m-%d"),
                    "chg30": float(d.iloc[-1] - prev.iloc[-1]) if len(prev) else None,
                    "chg30_pct": float(d.iloc[-1] / prev.iloc[-1] - 1) if len(prev) and prev.iloc[-1] else None,
                    "series": [round(float(x), 4) for x in d.iloc[-120:]]}
    if all(k in res for k in ("walcl", "rrp", "tga")):
        # Netto-Liquidität = Fed-Bilanz − Reverse Repo − Treasury-Konto (in Mrd. $)
        net = res["walcl"]["v"] / 1000 - res["rrp"]["v"] - res["tga"]["v"] / 1000
        res["netliq"] = {"name": "Netto-Liquidität der Fed", "unit": "Mrd. $", "v": round(net, 1)}
    if not res:
        raise RuntimeError("FRED nicht erreichbar" + ("" if os.environ.get("FRED_API_KEY") else " (FRED_API_KEY setzen)") + ": " + "; ".join(errs[:2]))
    return res


# ------------------------------------------------------------------ GPR-Index
def gpr() -> dict:
    raw = http_get("https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.xls", timeout=90, binary=True)
    df = pd.read_excel(io.BytesIO(raw))
    if "date" in df.columns:
        dcol = "date"
        df[dcol] = pd.to_datetime(df[dcol])
    else:  # Fallback: DAY als JJJJMMTT
        dcol = "DAY"
        df[dcol] = pd.to_datetime(df[dcol].astype(str), format="%Y%m%d")
    df = df.sort_values(dcol).dropna(subset=["GPRD"])
    s = df.set_index(dcol)["GPRD"].astype(float)
    ma7 = s.rolling(7).mean()
    hist = ma7[ma7.index >= ma7.index[-1] - pd.Timedelta(days=3 * 365)].dropna()
    act = df.set_index(dcol)["GPRD_ACT"].astype(float).rolling(7).mean() if "GPRD_ACT" in df else None
    thr = df.set_index(dcol)["GPRD_THREAT"].astype(float).rolling(7).mean() if "GPRD_THREAT" in df else None
    return {"date": s.index[-1].strftime("%Y-%m-%d"), "v": float(s.iloc[-1]), "ma7": float(ma7.iloc[-1]),
            "pct3y": float((hist < ma7.iloc[-1]).mean()), "ma7_30d": float(ma7.iloc[-31]) if len(ma7) > 31 else None,
            "acts": float(act.iloc[-1]) if act is not None else None, "threats": float(thr.iloc[-1]) if thr is not None else None,
            "series": [round(float(x), 1) for x in ma7.iloc[-180:].fillna(0)]}


# ------------------------------------------------------------------ IMF PortWatch
CHOKE = {"chokepoint6": "Straße von Hormus", "chokepoint4": "Bab el-Mandeb", "chokepoint1": "Suezkanal", "chokepoint2": "Panamakanal",
         "chokepoint5": "Straße von Malakka", "chokepoint11": "Taiwanstraße", "chokepoint3": "Bosporus", "chokepoint7": "Kap der Guten Hoffnung"}
PW = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/Daily_Chokepoints_Data/FeatureServer/0/query"


def portwatch() -> list[dict]:
    since = (datetime.now(timezone.utc) - timedelta(days=760)).strftime("%Y-%m-%d")
    ids = ",".join(f"'{k}'" for k in CHOKE)
    rows, off = [], 0
    while True:
        j = jget(PW, {"where": f"portid IN ({ids}) AND date >= DATE '{since}'", "outFields": "date,portid,n_total,n_tanker,n_container",
                      "orderByFields": "date ASC", "resultOffset": off, "resultRecordCount": 2000, "f": "json"}, timeout=60)
        feats = j.get("features", [])
        rows += [f["attributes"] for f in feats]
        if len(feats) < 2000:
            break
        off += 2000
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    out = []
    for pid, name in CHOKE.items():
        g = df[df.portid == pid].set_index("date").sort_index()
        if len(g) < 60:
            continue
        tot = g["n_total"].astype(float)
        ma7 = tot.rolling(7).mean()
        last = ma7.iloc[-1]
        y1 = tot[tot.index >= tot.index[-1] - pd.Timedelta(days=365)].mean()
        ago = ma7[ma7.index <= ma7.index[-1] - pd.Timedelta(days=364)]
        out.append({"id": pid, "name": name, "date": g.index[-1].strftime("%Y-%m-%d"), "ma7": round(float(last), 1),
                    "vs1y": float(last / y1 - 1) if y1 else None, "yoy": float(last / ago.iloc[-1] - 1) if len(ago) and ago.iloc[-1] else None,
                    "tanker7": round(float(g["n_tanker"].astype(float).rolling(7).mean().iloc[-1]), 1),
                    "series": [round(float(x), 1) for x in ma7.iloc[-120:].fillna(0)]})
    return out


SOURCES = [("polymarket", polymarket), ("deribit", deribit), ("stablecoins", stablecoins), ("okx", okx),
           ("fred", fred), ("gpr", gpr), ("portwatch", portwatch)]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "macro.json"
    prev = json.loads(path.read_text()) if path.exists() else {}
    res = {"ts": int(time.time())}
    for name, fn in SOURCES:
        t0 = time.time()
        try:
            res[name] = fn()
            mark(name, True, f"{time.time() - t0:.1f}s")
        except Exception as e:  # eine fehlerhafte Quelle darf die anderen nicht stoppen
            res[name] = prev.get(name)
            mark(name, False, str(e)[:200])
            print(f"{name}: FEHLER {e}")
    path.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")))
    print("Makro:", {k: ("ok" if res.get(k) else "–") for k, _ in SOURCES})


if __name__ == "__main__":
    main()
