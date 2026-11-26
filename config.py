"""Zentrale Pfade. Auf dem Server zeigt DATA_DIR auf das persistente Volume (z. B. /data)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DATA_DIR", ROOT / "data"))
RAW = DATA / "raw"
# Ausgabedateien für die Oberfläche: lokal web/data (für die Vorschau), auf dem Server im Volume
OUT = Path(os.environ.get("OUT_DIR", (DATA / "out") if os.environ.get("DATA_DIR") else ROOT / "web" / "data"))
for p in (RAW, OUT):
    p.mkdir(parents=True, exist_ok=True)
