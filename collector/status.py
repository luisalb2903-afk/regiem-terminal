"""Status je Datenquelle (für die Info-Seite und /api/status)."""
from __future__ import annotations

import json
import time

from config import OUT


def mark(source: str, ok: bool, detail: str = "") -> None:
    p = OUT / "status.json"
    try:
        st = json.loads(p.read_text()) if p.exists() else {}
    except (OSError, json.JSONDecodeError):
        st = {}
    entry = st.get(source, {})
    entry.update({"ok": ok, "ts": int(time.time()), "detail": detail})
    if ok:
        entry["last_ok"] = int(time.time())
    st[source] = entry
    p.write_text(json.dumps(st, ensure_ascii=False, indent=0))
