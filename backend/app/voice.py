"""Ses motoru köprüsü. engines/voice/venv içindeki sidecar/voice_runner.py toplu iş olarak çalışır.

Her aşama (seslendirme, altyazı zamanlaması) için süreç bir kere açılır, modeli bir kere
yükler, tüm öğeleri sırayla işler ve kapanır; kapanınca ekran kartı belleği tamamen boşalır.
Her öğenin sonucu bittiği anda gelir, böylece iş yarıda kesilirse biten öğeler kaybolmaz.
"""

import json
import logging
import os
import queue
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from app import gpu, power
from app.db import DATA_DIR, ROOT_DIR

log = logging.getLogger("videostudio.voice")

VOICE_DIR = Path(os.environ.get("VS_VOICE_DIR", ROOT_DIR / "engines" / "voice"))
_VENV_PYTHON = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
PYTHON = Path(os.environ.get("VS_VOICE_PYTHON", VOICE_DIR.joinpath("venv", *_VENV_PYTHON)))
RUNNER = ROOT_DIR / "backend" / "sidecar" / "voice_runner.py"
MODELS_DIR = VOICE_DIR / "models"
MANIFEST = json.loads((RUNNER.parent / "models.json").read_text(encoding="utf-8"))
PREFIX = "@@ "


class VoiceError(Exception):
    pass


class VoiceStopped(VoiceError):
    """İş duraklatıldı veya iptal edildi; süreç durduruldu."""


def installed() -> bool:
    return PYTHON.exists() and RUNNER.exists()


def model_status() -> dict[str, bool]:
    def ready(spec: dict) -> bool:
        folder = MODELS_DIR / spec["dir"]
        return all((folder / name).is_file() and (folder / name).stat().st_size == size
                   for name, size in spec["files"].items())

    return {key: ready(spec) for key, spec in MANIFEST.items()}


def _cuda_lib_path() -> dict[str, str]:
    """Linux'ta faster-whisper cuBLAS/cuDNN'i ses ortamının NVIDIA paketlerinden bulur.

    Yol yalnızca ses sürecine verilir; genel olsaydı ComfyUI'nin torch'u yanlış cuDNN'i yüklerdi.
    """
    if os.name == "nt":
        return {}
    dirs = sorted(str(p) for p in PYTHON.parent.parent.glob("lib/python3*/site-packages/nvidia/*/lib"))
    existing = os.environ.get("LD_LIBRARY_PATH", "")
    return {"LD_LIBRARY_PATH": os.pathsep.join(d for d in [*dirs, existing] if d)}


def _env() -> dict[str, str]:
    return {
        **os.environ,
        **_cuda_lib_path(),
        "VS_VOICE_MODELS": str(MODELS_DIR),
        "HF_HOME": str(VOICE_DIR / "hf"),
        "HF_HUB_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "PYTHONIOENCODING": "utf-8",
        "TOKENIZERS_PARALLELISM": "false",
        # Günlüğe yüzlerce satır ilerleme çubuğu yazılmasın.
        "HF_HUB_DISABLE_PROGRESS_BARS": "1",
        "TRANSFORMERS_VERBOSITY": "error",
    }


def run_batch(
    command: str,
    payload: dict,
    on_result: Callable[[dict], None],
    should_stop: Callable[[], bool] = lambda: False,
    runner: Path = RUNNER,
    label: str = "Ses motoru",
    python: Path | None = None,
    cwd: Path | None = None,
) -> None:
    """runner: yan süreç betiği (ses, dudak veya LTX). Günlük data/<betik adı>.log dosyasına yazılır.
    python / cwd: başka bir motorun ortamı (LTX: Wan2GP); verilmezse ses ortamı."""
    if python is None and not installed():
        raise VoiceError(f"{label} kurulu değil. Proje klasöründe scripts\\ses_kur.py çalıştırılmalı.")
    tmp = DATA_DIR / "tmp"
    tmp.mkdir(exist_ok=True)
    job = tmp / f"{command}_{uuid.uuid4().hex[:8]}.json"
    job.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    log_name = f"{runner.stem.removesuffix('_runner')}.log"
    log_file = open(DATA_DIR / log_name, "a", encoding="utf-8")
    log_file.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} {command} ({len(payload.get('items', []))} öğe)\n")
    log_file.flush()
    proc = subprocess.Popen(
        [str(python or PYTHON), "-u", str(runner), command, str(job)],
        stdout=subprocess.PIPE,
        stderr=log_file,
        env=_env(),
        cwd=str(cwd or VOICE_DIR),
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=power.creationflags(),
    )
    lines: queue.Queue[str | None] = queue.Queue()

    def pump() -> None:
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()
    finished = False
    try:
        while True:
            if should_stop():
                raise VoiceStopped("durduruldu")
            try:
                line = lines.get(timeout=0.5)
            except queue.Empty:
                continue
            if line is None:
                break
            if not line.startswith(PREFIX):
                log_file.write(line)
                continue
            msg = json.loads(line[len(PREFIX):])
            if msg.get("fatal"):
                raise VoiceError(msg["fatal"])
            if msg.get("done"):
                finished = True
            elif "id" in msg:
                on_result(msg)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        log_file.close()
        job.unlink(missing_ok=True)
    if not finished:
        raise VoiceError(f"{label} beklenmedik şekilde kapandı (kod {proc.returncode}). Ayrıntı: data/{log_name}")


def synthesize(items: list[dict], language: str, on_result, should_stop=lambda: False) -> None:
    """items: id, text, voice (örnek ses yolu veya None), out, exaggeration, cfg, seed."""
    with gpu.use("voice"):
        run_batch("tts", {"language": language, "items": items}, on_result, should_stop)


def transcribe(items: list[dict], language: str, on_result, should_stop=lambda: False) -> None:
    """items: id, audio, text. Sonuç: words = [{w, s, e}]."""
    with gpu.use("voice"):
        run_batch("align", {"language": language, "items": items}, on_result, should_stop)
