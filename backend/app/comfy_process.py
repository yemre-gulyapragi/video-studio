"""Taşınabilir ComfyUI'ı gerektiğinde başlatır, uygulama kapanınca kapatır.

ComfyUI ilk görsel işinde açılır (laptopta boşuna RAM tutmasın). Ayrıca elle
çalıştırılmış bir ComfyUI ayarlardaki adreste yanıt veriyorsa o kullanılır.
"""

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from app import comfy, power
from app.db import DATA_DIR, ROOT_DIR

log = logging.getLogger("videostudio.comfy")

WINDOWS = sys.platform == "win32"
PORTABLE = Path(os.environ.get("VS_COMFY_DIR", ROOT_DIR / "engines" / "ComfyUI_windows_portable"))
# Bulut imajında (Linux) ComfyUI kendi sanal ortamındadır; yolu VS_COMFY_PYTHON verir.
PYTHON = Path(os.environ.get("VS_COMFY_PYTHON", PORTABLE / "python_embeded" / "python.exe"))
MAIN = PORTABLE / "ComfyUI" / "main.py"
MODELS = PORTABLE / "ComfyUI" / "models"
START_TIMEOUT = 180

_process: subprocess.Popen | None = None
_lock = threading.Lock()


def installed() -> bool:
    return PYTHON.exists() and MAIN.exists()


def _complete(path: Path, size: int) -> bool:
    return path.is_file() and path.stat().st_size == size


def _ltx23_ready() -> bool:
    from app import ltx_gen  # ltx_gen bu modülü kullanıyor; döngüsel içe aktarma olmasın

    return ltx_gen.installed()


def model_status() -> dict[str, bool]:
    return {
        "sdxl": (MODELS / "checkpoints" / comfy.CHECKPOINT).exists(),
        "lightning": (MODELS / "loras" / comfy.LIGHTNING_LORA).exists(),
        "ipadapter": (MODELS / "ipadapter" / comfy.IPADAPTER_MODEL).exists()
        and (MODELS / "clip_vision" / comfy.CLIP_VISION).exists()
        and (PORTABLE / "ComfyUI" / "custom_nodes" / "ComfyUI_IPAdapter_plus").exists(),
        "ltxv": (MODELS / "checkpoints" / comfy.LTX_CHECKPOINT).exists()
        and (MODELS / "text_encoders" / comfy.LTX_TEXT_ENCODER).exists(),
        "flux": all(_complete(MODELS / rel, size) for rel, size in comfy.FLUX_FILES.items())
        and (MODELS / "text_encoders" / comfy.LTX_TEXT_ENCODER).exists()
        and (PORTABLE / "ComfyUI" / "custom_nodes" / "ComfyUI-GGUF").exists(),
        "wan": all(_complete(MODELS / rel, size) for rel, size in comfy.WAN_FILES.items())
        and (PORTABLE / "ComfyUI" / "custom_nodes" / "ComfyUI-GGUF").exists(),
        "wan_hizli": all(_complete(MODELS / rel, size) for rel, size in {**comfy.WAN_FILES, **comfy.WAN_FAST_FILES}.items())
        and (PORTABLE / "ComfyUI" / "custom_nodes" / "ComfyUI-GGUF").exists(),
        "ltx23": _ltx23_ready(),
    }


def ensure_running(base: str) -> None:
    """ComfyUI yanıt verene kadar bekler; kapalıysa ve kuruluysa başlatır."""
    if comfy.is_up(base):
        return
    with _lock:
        global _process
        if _process is None or _process.poll() is not None:
            if not installed():
                raise comfy.ComfyUnavailable(
                    "ComfyUI kurulu değil. Proje klasöründe scripts\\comfyui_kur.py çalıştırılmalı."
                )
            port = urlparse(base).port or 8188
            log_file = open(DATA_DIR / "comfyui.log", "a", encoding="utf-8")
            log.info("ComfyUI başlatılıyor (port %s)", port)
            _process = subprocess.Popen(
                [
                    str(PYTHON), "-s", str(MAIN),
                    *(["--windows-standalone-build"] if WINDOWS else []),
                    "--listen", "127.0.0.1",
                    "--port", str(port),
                    "--disable-auto-launch",
                    "--preview-method", "none",
                ],
                cwd=str(PORTABLE),
                stdout=log_file,
                stderr=subprocess.STDOUT,
                creationflags=power.creationflags(),
            )
    end = time.time() + START_TIMEOUT
    while time.time() < end:
        if comfy.is_up(base):
            return
        if _process is not None and _process.poll() is not None:
            raise comfy.ComfyUnavailable("ComfyUI açılırken kapandı. Ayrıntı: data/comfyui.log")
        time.sleep(1)
    raise comfy.ComfyUnavailable(f"ComfyUI {START_TIMEOUT} saniyede açılmadı. Ayrıntı: data/comfyui.log")


def running_here() -> bool:
    return _process is not None and _process.poll() is None


def lower_priority() -> None:
    """Arka plan modu sonradan açıldıysa çalışan ComfyUI'ın önceliği de düşer."""
    if running_here():
        power.lower_priority(_process.pid)


def stop() -> None:
    global _process
    if _process is None or _process.poll() is not None:
        return
    if WINDOWS:
        subprocess.run(
            ["taskkill", "/pid", str(_process.pid), "/T", "/F"],
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    else:
        _process.terminate()
        try:
            _process.wait(15)
        except subprocess.TimeoutExpired:
            _process.kill()
    _process = None
