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

OUT = Path(__file__).resolve().parents[1] / "web" / "data"
API = "https://api.anthropic.com/v1/messages"
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
TZ = ZoneInfo("Europe/Berlin")
MODELS = [("sent", "Sentiment"), ("mom", "Momentum"), ("crash", "Crash"), ("hmm", "HMM"),
          ("atr", "ATR Flux"), ("msar", "MS-AR"), ("pos", "Funding")]
RULES = ("Du bist der Marktanalyst im privaten Krypto-Terminal eines Traders, der nur Perpetuals auf Hyperliquid handelt. "
         "Arbeite ausschließlich mit den mitgelieferten Daten. Gib niemals Kauf- oder Verkaufsempfehlungen, Einstiege, Kursziele oder Hebel-Tipps. "
         "Beschreibe stattdessen Lage, Risiken und mögliche Szenarien im Konjunktiv (könnte, würde) und nenne Termine, um die herum Vorsicht sinnvoll ist. "
         "Wenn Daten fehlen, sag das offen. Schreibe auf Deutsch, klar und knapp.")
SCHEMA = ('{"stimmung":"bullish|bearish|neutral|gemischt","titel":"eine Zeile","lage":"2-3 Sätze","achtung":["3-5 Punkte"],'
          '"termine":[{"wann":"Fr 04.12. · 14:30","was":"Termin","wirkung":"mögliche Wirkung im Konjunktiv"}],'
          '"szenarien":{"hoch":"1-2 Sätze","runter":"1-2 Sätze"},"hinweis":"Kein Trading-Signal und keine Anlageberatung."}')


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
        regs = [_reg(e[tf]["m"])[0] for e in s["coins"] if tf in e]
        L.append(f"Marktbreite {tf.upper()}: {regs.count('Bullish')} bullish / {regs.count('Neutral')} neutral / {regs.count('Bearish')} bearish.")
    st = h.get("stats")
    if st:
        L.append(f"Fear & Greed {st['fng']} ({st['fng_label']}); Coins im Plus 24h: {st['up']} von {st['n']}; "
                 f"OI gesamt {st['oi']/1e9:.2f} Mrd. $; Volumen 24h {st['vol']/1e9:.2f} Mrd. $; OI-gewichtetes Funding {st['fund_w']*24*365*100:.1f} % p. a.")
    L.append("Modelle 0-100, über 50 bullish (Crash umgekehrt): " + ", ".join(nm for _, nm in MODELS))
    for e in s["coins"]:
        chg = (e["px"] / e["prev"] - 1) * 100 if e.get("px") and e.get("prev") else 0
        parts = []
        for tf in ("1d", "4h"):
            if tf in e:
                r, k, nn = _reg(e[tf]["m"])
                parts.append(f"{tf.upper()} {r} {k}/{nn}")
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
    for g, lab in (("crypto", "Krypto-Schlagzeilen"), ("world", "Makro/Welt-Schlagzeilen")):
        items = n["groups"].get(g, [])[:10]
        if items:
            L.append(lab + ": " + " | ".join(f"[{x['src']}] {x['title']}" for x in items))
    return "\n".join(L)


def call_claude(prompt: str, max_tokens: int = 1500) -> str:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY fehlt")
    r = requests.post(API, timeout=120, headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                      json={"model": MODEL, "max_tokens": max_tokens, "messages": [{"role": "user", "content": prompt}]})
    r.raise_for_status()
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
