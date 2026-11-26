"""Regime Terminal – Server.

Liefert die Web-App aus und aktualisiert Daten und Modelle automatisch:
stündlich kurz nach jeder vollen Stunde (UTC), damit neue 4H- und Tageskerzen sofort einfließen.

Start:  uvicorn server:app --host 0.0.0.0 --port 8000
Umgebungsvariablen:
  TERMINAL_USER / TERMINAL_PASSWORD   Zugangsschutz (Basic Auth); ohne Angabe offen
  UPDATE_MINUTE                       Minute nach der vollen Stunde für das Update (Standard 2)
"""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
USER = os.environ.get("TERMINAL_USER")
PASSWORD = os.environ.get("TERMINAL_PASSWORD")
UPDATE_MINUTE = int(os.environ.get("UPDATE_MINUTE", "2"))

security = HTTPBasic(auto_error=False)
STATUS: dict = {"last_ok": None, "last_error": None, "running": False, "duration_s": None}


def guard(cred: HTTPBasicCredentials | None = Depends(security)) -> None:
    if not (USER and PASSWORD):
        return
    ok = cred is not None and secrets.compare_digest(cred.username, USER) and secrets.compare_digest(cred.password, PASSWORD)
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, headers={"WWW-Authenticate": "Basic"})


def run_update() -> None:
    if STATUS["running"]:
        return
    STATUS["running"] = True
    t0 = time.time()
    try:
        for args in (["-m", "collector.fetch_all"], ["-m", "models.build"]):
            r = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True, timeout=3000)
            if r.returncode != 0:
                raise RuntimeError(r.stderr[-2000:])
        STATUS["last_ok"] = datetime.now(timezone.utc).isoformat()
        STATUS["last_error"] = None
    except Exception as e:  # Fehler sichtbar machen, Server läuft weiter
        STATUS["last_error"] = f"{datetime.now(timezone.utc).isoformat()}: {e}"
    finally:
        STATUS["running"] = False
        STATUS["duration_s"] = round(time.time() - t0)


def scheduler() -> None:
    if not (WEB / "data" / "summary.json").exists():
        run_update()
    while True:
        now = datetime.now(timezone.utc)
        wait = ((UPDATE_MINUTE - now.minute) % 60) * 60 - now.second
        time.sleep(wait if wait > 0 else 3600 + wait)
        run_update()


app = FastAPI(title="Regime Terminal", docs_url=None, redoc_url=None, dependencies=[Depends(guard)])


@app.on_event("startup")
def _start() -> None:
    threading.Thread(target=scheduler, daemon=True).start()


@app.get("/api/status")
def api_status() -> JSONResponse:
    return JSONResponse(STATUS)


@app.post("/api/update")
def api_update() -> JSONResponse:
    threading.Thread(target=run_update, daemon=True).start()
    return JSONResponse({"started": True})


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=WEB), name="web")
