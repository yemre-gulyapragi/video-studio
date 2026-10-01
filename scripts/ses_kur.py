"""Ses ve dudak motorları: seslendirme (Chatterbox Multilingual), altyazı zamanlaması (faster-whisper),
dudak senkronu (MuseTalk 1.5 + YuNet yüz bulucu) ve FFmpeg.

Ses motoru PyTorch istediği için uygulamanın .venv'ine değil engines/voice/venv'e kurulur.
Modeller backend/sidecar/models.json'daki sabit sürümlerle engines/voice/models altına iner
(HF önbelleği kullanılmaz; hf_xet indiricisi bazı ağlarda veri almadan takılıyor).
Yeniden çalıştırmak güvenlidir; olanı atlar, yarım kalanı devam ettirir.

Kullanım:  .venv\\Scripts\\python.exe scripts\\ses_kur.py
Lisanslar: Chatterbox MIT, faster-whisper MIT, Whisper large-v3-turbo ağırlıkları MIT,
MuseTalk 1.5 MIT, sd-vae-ft-mse MIT, whisper-tiny Apache 2.0, YuNet MIT, OpenCV Apache 2.0.
"""

import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VOICE = ROOT / "engines" / "voice"
VENV = VOICE / "venv"
PYTHON = VENV / "Scripts" / "python.exe"
RUNNER = ROOT / "backend" / "sidecar" / "voice_runner.py"
FFMPEG_DIR = ROOT / "engines" / "ffmpeg"
FFMPEG_ZIP = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"

TORCH = ["torch==2.6.0", "torchaudio==2.6.0", "--index-url", "https://download.pytorch.org/whl/cu124"]
PACKAGES = ["chatterbox-tts==0.1.7", "faster-whisper==1.2.1", "opencv-python-headless==4.10.0.84"]


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def run(*args: str) -> None:
    subprocess.run(list(args), check=True)


def base_python() -> list[str]:
    # chatterbox 3.13+ için torch 2.9 ister; 2.6 ile test edildiği için 3.10-3.12 kullanılır.
    if (3, 10) <= sys.version_info[:2] <= (3, 12):
        return [sys.executable]
    return ["py", "-3.12"]


def install_venv() -> None:
    if not PYTHON.exists():
        log("ses ortamı oluşturuluyor (engines/voice/venv)")
        VOICE.mkdir(parents=True, exist_ok=True)
        run(*base_python(), "-m", "venv", str(VENV))
        run(str(PYTHON), "-m", "pip", "install", "--upgrade", "pip", "-q")
    probe = subprocess.run(
        [str(PYTHON), "-c", "import torch, chatterbox, faster_whisper, cv2; print(torch.cuda.is_available())"],
        capture_output=True,
        text=True,
    )
    if probe.returncode == 0:
        log(f"ses paketleri var (CUDA: {probe.stdout.strip()})")
        return
    log("PyTorch 2.6 (CUDA 12.4) kuruluyor, ~2.5 GB")
    run(str(PYTHON), "-m", "pip", "install", *TORCH)
    log("Chatterbox, faster-whisper ve OpenCV kuruluyor")
    run(str(PYTHON), "-m", "pip", "install", *PACKAGES)


def download_models() -> None:
    log("ses, altyazı ve dudak modelleri indiriliyor (~8.7 GB, yarım kalırsa devam eder)")
    env = {**os.environ, "VS_VOICE_MODELS": str(VOICE / "models")}
    subprocess.run([str(PYTHON), str(RUNNER), "download"], check=True, env=env)


def install_ffmpeg() -> None:
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        log(f"FFmpeg var: {shutil.which('ffmpeg')}")
        return
    if (FFMPEG_DIR / "bin" / "ffmpeg.exe").exists():
        log("FFmpeg var: engines/ffmpeg")
        return
    import httpx

    archive = FFMPEG_DIR.with_suffix(".zip")
    FFMPEG_DIR.parent.mkdir(parents=True, exist_ok=True)
    log("FFmpeg indiriliyor (~100 MB)")
    with httpx.stream("GET", FFMPEG_ZIP, follow_redirects=True, timeout=120) as r:
        r.raise_for_status()
        with open(archive, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    with zipfile.ZipFile(archive) as z:
        top = z.namelist()[0].split("/")[0]
        z.extractall(FFMPEG_DIR.parent)
    shutil.move(str(FFMPEG_DIR.parent / top), str(FFMPEG_DIR))
    archive.unlink()
    log("FFmpeg kuruldu: engines/ffmpeg")


def main() -> None:
    install_ffmpeg()
    install_venv()
    download_models()
    log("TAMAM")


if __name__ == "__main__":
    sys.exit(main())
