"""Regime Terminal – Server.

Liefert die Web-App aus und hält alle Datenquellen aktuell:
  stündlich (Minute UPDATE_MINUTE, UTC): Hyperliquid, News, Makro, LunarCrush, CoinGlass, ETF-Flüsse, Modelle, Startseite, KI
  alle 4 Stunden (nach Schluss der 4H-Kerze): Coinalyze-Derivate aller Börsen, danach Modelle neu
Beim allerersten Start (leeres Datenverzeichnis) wird die komplette Historie geladen.

Start:  uvicorn server:app --host 0.0.0.0 --port 8000
Umgebungsvariablen:
  TERMINAL_USER / TERMINAL_PASSWORD   Zugangsschutz (Basic Auth); ohne Angabe offen
  DATA_DIR                            Datenverzeichnis (auf Railway das Volume, z. B. /data)
  UPDATE_MINUTE                       Minute nach der vollen Stunde für das Update (Standard 2)
  COINALYZE_API_KEY, COINGLASS_API_KEY, LUNARCRUSH_API_KEY, SOSO_API_KEY   Datenquellen
  ANTHROPIC_API_KEY, CLAUDE_MODEL     KI-Einschätzung (alle 4 Std.) und Rückfragen; Standard-Modell claude-sonnet-5-5
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from config import OUT, RAW, ROOT

WEB = ROOT / "web"
USER = os.environ.get("TERMINAL_USER")
PASSWORD = os.environ.get("TERMINAL_PASSWORD")
UPDATE_MINUTE = int(os.environ.get("UPDATE_MINUTE", "2"))
OPEN_PATHS = {"/healthz"}

STATUS: dict = {"last_ok": None, "last_error": None, "running": False, "duration_s": None, "jobs": {}}
BUILD_LOCK = threading.Lock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def has(key: str) -> bool:
    return bool(os.environ.get(key))


def step_timeout(args: list[str]) -> int:
    """Obergrenze je Schritt: eine hängende Quelle darf den Rest nicht blockieren."""
    mod = args[1]
    if mod == "collector.fetch_all":
        return 5400 if "--only-funding" in args else 3600 if "--full" in args else 1500
    if mod == "collector.coinalyze":
        return 3600
    if mod.startswith("models."):
        return 2400
    return 600


def run_py(args: list[str], timeout: int | None = None) -> None:
    try:
        r = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout or step_timeout(args))
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{' '.join(args)}: Zeitlimit überschritten")
    if r.returncode != 0:
        raise RuntimeError(f"{' '.join(args)}: {(r.stderr or r.stdout)[-1200:]}")


def run_job(name: str, steps: list[list[str]]) -> None:
    """Schritte nacheinander; fällt eine Quelle aus, laufen die anderen weiter."""
    info = STATUS["jobs"].setdefault(name, {})
    if info.get("running"):
        return
    info.update(running=True, started=now_iso())
    if name == "stündlich":
        STATUS["running"] = True
    t0, errs = time.time(), []
    for args in steps:
        try:
            if args[1].startswith("models."):
                with BUILD_LOCK:
                    run_py(args)
            else:
                run_py(args)
        except Exception as e:  # Fehler sichtbar machen, Server läuft weiter
            errs.append(str(e)[-800:])
    info.update(running=False, duration_s=round(time.time() - t0), last_run=now_iso(), errors=errs)
    if not errs:
        info["last_ok"] = info["last_run"]
    if name in ("stündlich", "Erststart", "Quellen"):
        STATUS.update(running=False, duration_s=info["duration_s"])
        if errs:
            STATUS["last_error"] = f"{now_iso()}: " + " | ".join(errs)[-1500:]
        else:
            STATUS.update(last_ok=now_iso(), last_error=None)


def sources(full: bool = False) -> list[list[str]]:
    # ohne --full: fehlende Coins lädt fetch_all komplett, vorhandene (Volume) nur inkrementell
    busy = STATUS["jobs"].get("Funding-Historie", {}).get("running")  # nicht doppelt an der Hyperliquid-API ziehen
    s = [["-m", "collector.fetch_all", "--skip-funding"] if full or busy else ["-m", "collector.fetch_all"],
         ["-m", "collector.news"], ["-m", "collector.macro"]]
    if has("LUNARCRUSH_API_KEY"):
        s.append(["-m", "collector.lunarcrush"])
    if has("SOSO_API_KEY"):
        s.append(["-m", "collector.etf"])
    if has("COINGLASS_API_KEY"):
        s.append(["-m", "collector.coinglass"])
    return s


def models() -> list[list[str]]:
    s = [["-m", "models.build"], ["-m", "models.home"]]
    if has("ANTHROPIC_API_KEY"):
        s.append(["-m", "models.briefing"])
    return s


def hourly() -> None:
    run_job("stündlich", sources() + models())


def derivatives(full: bool = False) -> None:
    if has("COINALYZE_API_KEY"):
        run_job("Derivate", [["-m", "collector.coinalyze", *(["--full"] if full else [])], ["-m", "models.build"], ["-m", "models.home"]])


def catch_up() -> None:
    """Fehlende Historie nachladen (auch nach einem Neustart mitten im Erststart): Derivate aller Börsen, Funding."""
    if has("COINALYZE_API_KEY") and not (RAW / "coinalyze" / "agg" / "BTC_4h.json").exists():
        derivatives(full=True)
    try:
        coins = json.loads((RAW / "universe.json").read_text())
    except (OSError, ValueError):
        coins = []
    if any(not (RAW / "funding" / f"{c}.json").exists() for c in coins):
        run_job("Funding-Historie", [["-m", "collector.fetch_all", "--only-funding"], ["-m", "models.build"], ["-m", "models.home"]])


def bootstrap() -> None:
    """Erster Start mit leerem Volume: erst Kerzen und Modelle (Seite steht nach wenigen Minuten), dann die übrigen Quellen,
    danach Derivate aller Börsen und Funding-Historie."""
    first = sources(full=True)
    run_job("Erststart", first[:2] + [["-m", "models.build"], ["-m", "models.home"]])
    run_job("Quellen", first[2:] + models())
    catch_up()


def scheduler() -> None:
    if not (OUT / "summary.json").exists():
        bootstrap()
    else:
        threading.Thread(target=catch_up, daemon=True).start()
    while True:
        now = datetime.now(timezone.utc)
        wait = ((UPDATE_MINUTE - now.minute) % 60) * 60 - now.second
        time.sleep(wait if wait > 0 else 3600 + wait)
        hour = datetime.now(timezone.utc).hour
        if hour % 4 == 0:  # 4H-Kerze geschlossen: Derivate parallel holen
            threading.Thread(target=derivatives, daemon=True).start()
        hourly()


app = FastAPI(title="Regime Terminal", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    if USER and PASSWORD and request.url.path not in OPEN_PATHS:
        ok = False
        h = request.headers.get("authorization", "")
        if h[:6].lower() == "basic ":
            try:
                u, _, p = base64.b64decode(h[6:]).decode("utf-8").partition(":")
                ok = secrets.compare_digest(u.encode(), USER.encode()) & secrets.compare_digest(p.encode(), PASSWORD.encode())
            except (ValueError, UnicodeDecodeError):
                ok = False
        if not ok:
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Regime Terminal", charset="UTF-8"'})
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    return resp


@app.on_event("startup")
def _start() -> None:
    threading.Thread(target=scheduler, daemon=True).start()


@app.get("/healthz")
def healthz() -> JSONResponse:
    return JSONResponse({"ok": True})


@app.get("/api/status")
def api_status() -> JSONResponse:
    return JSONResponse({**STATUS, "ai": has("ANTHROPIC_API_KEY"), "data": (OUT / "summary.json").exists()})


_last_ask = [0.0]


@app.post("/api/ask")
def api_ask(payload: dict = Body(...)) -> JSONResponse:
    """Rückfrage an die KI. Der Prompt kommt von der eigenen Oberfläche (inkl. Marktdaten)."""
    if not has("ANTHROPIC_API_KEY"):
        return JSONResponse({"error": "KI nicht eingerichtet", "code": "not_granted"}, status_code=503)
    if time.time() - _last_ask[0] < 2:
        return JSONResponse({"error": "Zu viele Anfragen", "code": "rate_limited"}, status_code=429)
    _last_ask[0] = time.time()
    prompt = str(payload.get("prompt", ""))[:60000]
    if not prompt:
        return JSONResponse({"error": "Leere Anfrage"}, status_code=400)
    from models.briefing import call_claude
    try:
        return JSONResponse({"text": call_claude(prompt, max_tokens=900)})
    except Exception as e:  # Fehler der API an die Oberfläche melden
        return JSONResponse({"error": str(e)[:300]}, status_code=502)


@app.post("/api/update")
def api_update() -> JSONResponse:
    threading.Thread(target=hourly, daemon=True).start()
    return JSONResponse({"started": True})


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/data", StaticFiles(directory=OUT, check_dir=False), name="data")
app.mount("/", StaticFiles(directory=WEB), name="web")
