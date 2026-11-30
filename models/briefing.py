"""KI-Einschätzung für die Startseite über die Claude-API.

Braucht ANTHROPIC_API_KEY (optional CLAUDE_MODEL, Standard claude-sonnet-5-5).
Ohne Schlüssel bleibt die bestehende Einschätzung unverändert.
Aufruf: python -m models.briefing [--force]
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from config import OUT
API = "https://api.anthropic.com/v1/messages"
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
TZ = ZoneInfo("Europe/Berlin")
MODELS = [("sent", "Sentiment"), ("mom", "Momentum"), ("crash", "Crash"), ("hmm", "HMM"),
          ("atr", "ATR Flux"), ("msar", "MS-AR"), ("pos", "Funding")]
RULES = ("Du bist der Marktanalyst im privaten Krypto-Terminal eines Traders, der nur Perpetuals auf Hyperliquid handelt. "
         "Arbeite ausschließlich mit den mitgelieferten Daten. Gib niemals Kauf- oder Verkaufsempfehlungen, Einstiege, Kursziele oder Hebel-Tipps. "
         "Beschreibe stattdessen Lage, Risiken und mögliche Szenarien im Konjunktiv (könnte, würde) und nenne Termine, um die herum Vorsicht sinnvoll ist. "
         "Gewichte Makro (Zinsen, Dollar, Liquidität), Kapitalflüsse (ETFs, Stablecoins), Positionierung (Funding, Whales, Liquidationen) "
         "und Geopolitik nach ihrer Bedeutung für die nächsten Tage. Polymarket-Werte sind Markterwartungen, keine Gewissheiten. "
         "Wenn Daten fehlen, sag das offen. Schreibe auf Deutsch, klar und knapp.")
SCHEMA = ('{"stimmung":"bullish|bearish|neutral|gemischt","titel":"eine Zeile","lage":"2-3 Sätze","achtung":["3-5 Punkte"],'
          '"termine":[{"wann":"Fr 04.12. · 14:30","was":"Termin","wirkung":"mögliche Wirkung im Konjunktiv"}],'
          '"szenarien":{"hoch":"1-2 Sätze","runter":"1-2 Sätze"},"hinweis":"Kein Trading-Signal und keine Anlageberatung."}')


def _kreg(inf: dict) -> str:
    """Konsens wie im Terminal (Durchschnitt aller Modelle, siehe models/consensus.py)."""
    r = inf.get("reg")
    return "–" if r is None else {1: "Bullish", 0: "Neutral", -1: "Bearish"}[r]


def _reg(m: dict, thr: int = 50) -> tuple[str, int, int]:
    k = n = 0
    for key, v in m.items():
        if v is None:
            continue
        n += 1
        k += (v < thr) if key == "crash" else (v >= thr)
    if n < 3:
        return "–", k, n
    b = n // 3
    return ("Bullish" if k >= n - b else "Bearish" if k <= b else "Neutral"), k, n


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, TZ).strftime("%a %d.%m. %H:%M")


def build_context() -> str:
    s = json.loads((OUT / "summary.json").read_text())
    h = json.loads((OUT / "home.json").read_text()) if (OUT / "home.json").exists() else {}
    n = json.loads((OUT / "news.json").read_text()) if (OUT / "news.json").exists() else {"groups": {}}
    L = [f"Zeitpunkt: {datetime.now(TZ):%d.%m.%Y %H:%M} (Europe/Berlin). Daten-Stand: {_fmt_ts(s['generated'] / 1000)}."]
    for tf in ("1d", "4h"):
        regs = [_kreg(e[tf]) for e in s["coins"] if tf in e]
        L.append(f"Marktbreite {tf.upper()}: {regs.count('Bullish')} bullish / {regs.count('Neutral')} neutral / {regs.count('Bearish')} bearish.")
    st = h.get("stats")
    if st:
        L.append(f"Fear & Greed {st['fng']} ({st['fng_label']}); Coins im Plus 24h: {st['up']} von {st['n']}; "
                 f"OI gesamt {st['oi']/1e9:.2f} Mrd. $; Volumen 24h {st['vol']/1e9:.2f} Mrd. $; OI-gewichtetes Funding {st['fund_w']*24*365*100:.1f} % p. a.")
    L.append("Modelle 0-100, über 50 bullish (Crash umgekehrt): " + ", ".join(nm for _, nm in MODELS)
             + ". Konsens-Score = Durchschnitt aller Modelle (0–100); 1D bullish über 55, bearish unter 45; "
             "4H bullish ab 65 (bis unter 55), bearish ab 35 (bis über 45). Trefferquoten liegen typisch bei 50–55 %, "
             "der Vorteil kommt aus größeren Gewinnen als Verlusten; in 2024–2026 waren bearishe Signale deutlich verlässlicher als bullishe.")
    for e in s["coins"]:
        chg = (e["px"] / e["prev"] - 1) * 100 if e.get("px") and e.get("prev") else 0
        parts = []
        for tf in ("1d", "4h"):
            if tf in e:
                parts.append(f"{tf.upper()} {_kreg(e[tf])} (Score {e[tf].get('kons')})")
        line = f"- {e['coin']}: {e['px']} $, 24h {chg:+.1f} %, {', '.join(parts)}, Funding {(e.get('fund') or 0)*24*365*100:+.1f} % p. a."
        if e["coin"] in ("BTC", "ETH") and "1d" in e:
            line += " | 1D-Modelle: " + ", ".join(f"{nm} {e['1d']['m'].get(k)}" for k, nm in MODELS)
            if e["1d"].get("crash_p") is not None:
                line += f" | Crash 1D {e['1d']['crash_p']*100:.0f} % für ≥{e['1d']['crash_thr']*100:.0f} % in 14 T (normal {e['1d']['crash_base']*100:.0f} %)"
        L.append(line)
    if h.get("hot"):
        L.append("Heißeste Coins: " + ", ".join(f"{x['coin']} (Vol {x['volRatio']}x, {x['chg']*100:+.1f} %)" for x in h["hot"]))
    if h.get("events"):
        L.append("Termine: " + "; ".join(f"{_fmt_ts(x['ts'])} {x['cc']} {x['title']}" + (f" (Prognose {x['forecast']}, zuvor {x['previous']})" if x.get("forecast") else "") for x in h["events"][:8]))
    L += macro_context() + flow_context(s)
    for g, lab in (("crypto", "Krypto-Schlagzeilen"), ("world", "Makro/Welt-Schlagzeilen")):
        items = n["groups"].get(g, [])[:10]
        if items:
            L.append(lab + ": " + " | ".join(f"[{x['src']}] {x['title']}" for x in items))
    return "\n".join(L)


def _load(name: str):
    p = OUT / name
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except (OSError, json.JSONDecodeError):
        return None


def _pct(v, d=1):
    return "–" if v is None else f"{v * 100:+.{d}f} %"


def macro_context() -> list[str]:
    m = _load("macro.json")
    if not m:
        return []
    L = []
    fr = m.get("fred", {})
    parts = [f"{x['name']} {x['v']:g}{(' ' + x['unit']) if x.get('unit') in ('%', '$') else ''} (30 T: {x['chg30']:+.2f})"
             for k in ("dxy", "us10y", "us2y", "vix", "brent", "hy", "be10", "spx") if (x := fr.get(k)) and x.get("chg30") is not None]
    if parts:
        L.append("Makro (FRED, Veränderung 30 Tage): " + "; ".join(parts) + (f"; Fed-Netto-Liquidität {fr['netliq']['v']:g} Mrd. $" if fr.get("netliq") else "") + ".")
    if (st := m.get("stablecoins")):
        L.append(f"Stablecoins im Umlauf: {st['mcap'] / 1e9:.0f} Mrd. $, 7 T {_pct(st['chg7'])}, 30 T {_pct(st['chg30'])}.")
    if (de := m.get("deribit")):
        L.append("Optionen (Deribit): " + "; ".join(f"{c} DVOL {d['dvol']} (vor 30 T {d['dvol_30d']}), Put/Call-OI {d['pc_oi']}" for c, d in de.items()) + ".")
    if (ok := m.get("okx")):
        L.append("OKX Long/Short-Konten: " + "; ".join(f"{c} {d['ls_ratio']} (Ø 30 T {d['ls_30d_avg']:.2f}), Taker-Kaufanteil {d['taker_buy_share'] * 100:.1f} %" for c, d in ok.items()) + ".")
    if (g := m.get("gpr")):
        L.append(f"Geopolitischer Risiko-Index (7 T): {g['ma7']:.0f}, höher als {g['pct3y'] * 100:.0f} % der letzten 3 Jahre (vor 30 T {g['ma7_30d']:.0f}).")
    if (pw := m.get("portwatch")):
        L.append("Meerengen, Schiffe pro Tag (7-T-Schnitt) und Abweichung vom 12-Monats-Schnitt: " + "; ".join(f"{c['name']} {c['ma7']:.0f} ({_pct(c['vs1y'], 0)})" for c in pw) + ".")
    pm = [e for e in m.get("polymarket", []) if not any(w in e["title"].lower() for w in ("prime minister", "election", "leader"))]
    if pm:
        L.append("Polymarket-Wahrscheinlichkeiten: " + " | ".join(f"{e['title']}: " + ", ".join(f"{o['label']} {o['p'] * 100:.0f} %" for o in e["outcomes"][:3]) for e in pm))
    return L


def flow_context(s: dict) -> list[str]:
    L = []
    etf = _load("etf.json") or {}
    flows = [f"{k} letzter Tag {v['last'] / 1e6:+.0f} Mio. $, 5 T {v['sum5'] / 1e6:+.0f} Mio. $, Serie {v['streak']:+d} Tage" for k, v in etf.items() if isinstance(v, dict) and "last" in v]
    if flows:
        L.append("Spot-ETF-Flüsse USA: " + "; ".join(flows) + ".")
    dv = []
    for e in s["coins"][:15]:
        a, b = (e.get("1d") or {}).get("dv"), (e.get("4h") or {}).get("dv")
        if a:
            liq = (b or {}).get("liq24_l", a.get("liq_l")), (b or {}).get("liq24_s", a.get("liq_s"))
            tb = (b or {}).get("taker_buy")
            dv.append(f"{e['coin']} OI {(a.get('oi') or 0) / 1e9:.2f} Mrd. $ ({_pct(a.get('oi_chg'))}), Liq. 24h Longs {(liq[0] or 0) / 1e6:.0f} / Shorts {(liq[1] or 0) / 1e6:.0f} Mio. $"
                      + (f", Taker-Käufe {tb * 100:.1f} %" if tb else "") + (f", L/S-Konten {a['lsr']}" if a.get("lsr") else ""))
    if dv:
        L.append("Derivate über alle großen Börsen (Coinalyze, CoinGlass): " + "; ".join(dv) + ".")
    w = _load("whales.json")
    if w and w.get("coins"):
        top = sorted(w["coins"].items(), key=lambda kv: -(kv[1]["long"] + kv[1]["short"]))[:8]
        L.append("Hyperliquid-Whales (CoinGlass; long/short in Mio. $, Ø Hebel, unrealisierter Gewinn): "
                 + "; ".join(f"{c} {x['long'] / 1e6:.0f}/{x['short'] / 1e6:.0f}, {x['avg_lev']}×, {x['pnl'] / 1e6:+.1f} Mio. $" for c, x in top) + ".")
        if w.get("alerts"):
            L.append("Letzte Whale-Trades: " + "; ".join(f"{a['coin']} {'eröffnet' if a['action'] == 'open' else 'schließt'} {a['side']} {a['value'] / 1e6:.1f} Mio. $" for a in w["alerts"][:8]) + ".")
    so = _load("social.json")
    if so:
        sc = so.get("coins", {})
        L.append("Social (LunarCrush; Galaxy Score / positive Stimmung %): " + "; ".join(f"{c} {sc[c]['galaxy_score']}/{sc[c]['sentiment']}" for c in ("BTC", "ETH", "SOL", "HYPE", "XRP") if c in sc) + ".")
        if so.get("posts"):
            L.append("Meistgelesene X-Posts: " + " | ".join(f"[{x['author']}] {x['text'][:160]}" for x in so["posts"][:8]))
    return L


def call_claude(prompt: str, max_tokens: int = 1500) -> str:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY fehlt")
    r = requests.post(API, timeout=120, headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                      json={"model": MODEL, "max_tokens": max_tokens, "messages": [{"role": "user", "content": prompt}]})
    if r.status_code != 200:  # Meldung der API weitergeben (z. B. Guthaben, Modellname), Schlüssel nie
        try:
            msg = r.json().get("error", {}).get("message", "")
        except ValueError:
            msg = r.text[:200]
        raise RuntimeError(f"Claude-API HTTP {r.status_code}: {msg[:300]}")
    return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")


def generate(force: bool = False, max_age_h: float = 4) -> None:
    p = OUT / "briefing.json"
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("Kein ANTHROPIC_API_KEY – Einschätzung bleibt unverändert.")
        return
    if p.exists() and not force:
        old = json.loads(p.read_text())
        if time.time() - old.get("ts", 0) < max_age_h * 3600:
            print("Einschätzung noch aktuell.")
            return
    prompt = f"{RULES}\n\nMARKTDATEN:\n{build_context()}\n\nErstelle die Tageseinschätzung. Antworte nur mit JSON in genau diesem Format: {SCHEMA}"
    text = call_claude(prompt)
    data = json.loads(text[text.find("{"): text.rfind("}") + 1])
    data.update({"ts": int(time.time()), "von": "Claude"})
    p.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print("Einschätzung erstellt:", data.get("titel"))


if __name__ == "__main__":
    generate(force="--force" in sys.argv)
