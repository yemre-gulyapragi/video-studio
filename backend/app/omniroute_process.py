"""Yerel OmniRoute yönlendiricisini uygulama açılınca başlatır, kapanınca kapatır.

Zaten çalışan bir OmniRoute varsa (elle açılmış) ona dokunulmaz. OmniRoute hiç
kurulu değilse veya açılamazsa sorun değil: gemini.generate_json doğrudan Gemini'ye düşer.
"""

import logging
import shutil
import subprocess
import sys
import threading
from urllib.parse import urlparse

import httpx
from sqlmodel import Session

from app.db import DATA_DIR, engine
from app.routers.settings import read_all

log = logging.getLogger("videostudio.omniroute")

WINDOWS = sys.platform == "win32"
_process: subprocess.Popen | None = None


def _alive(url: str) -> bool:
    try:
        httpx.get(url.rstrip("/") + "/models", timeout=2)
        return True
    except httpx.HTTPError:
        return False


def _start() -> None:
    global _process
    with Session(engine) as session:
        s = read_all(session)
    url = s["omniroute_url"]
    if s["llm_provider"] != "omniroute" or urlparse(url).hostname not in ("127.0.0.1", "localhost") or _alive(url):
        return
    exe = shutil.which("omniroute")
    if not exe:
        log.warning("OmniRoute kurulu değil; istemler doğrudan Gemini ile yazılacak")
        return
    out = open(DATA_DIR / "omniroute.log", "ab")
    _process = subprocess.Popen(
        [exe, "serve"], stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0,
    )
    log.info("OmniRoute başlatıldı (pid %s)", _process.pid)


def start() -> None:
    threading.Thread(target=_start, daemon=True).start()


def stop() -> None:
    if _process and _process.poll() is None:
        if WINDOWS:
            subprocess.run(["taskkill", "/pid", str(_process.pid), "/T", "/F"], capture_output=True)
        else:
            _process.terminate()
