"""LTX-2.3 (Wan2GP) ile konuşan klip: video, çekimin seslendirmesine göre üretilir; ağız sese oturur.

25 Ekim denemesi (RTX 4050 6 GB / 16 GB RAM): 1280x704, 5 sn, 8 adım, Q4 22B, profil 5 ~6 dk 40 sn;
RAM'in tamamını kullanıyor, o yüzden üretimden önce ComfyUI kapatılır. Model bir kez yüklenir, videonun
bütün hareketli çekimleri art arda üretilir (sidecar/ltx_runner.py); biten klip hemen kaydedilir.
"""

import logging
import os
from collections.abc import Callable
from pathlib import Path

from app import comfy_process, gpu, media, voice
from app.db import ROOT_DIR

log = logging.getLogger("videostudio.ltx")

WAN2GP = Path(os.environ.get("VS_WAN2GP_DIR", ROOT_DIR / "engines" / "Wan2GP"))
PYTHON = WAN2GP / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
RUNNER = voice.RUNNER.parent / "ltx_runner.py"
MODEL_TYPE = "ltx2_22B_distilled_gguf_q4_k_m"
# 16 GB RAM'e sığması için en az bellek kullanan profil; sabitlenmiş RAM payı düşük tutulur.
# SageAttention 2 (25 Ekim, Wan2GP ortamına triton-windows + sageattention cu128 wheel): aynı çekim
# görsel farksız, model yükleme dahil 8 dk -> 7,4 dk.
CLI_ARGS = ["--offline", "--profile", "5", "--perc-reserved-mem-max", "0.2", "--attention", "sage2"]
SIZES = {"9:16": (704, 1280), "16:9": (1280, 704), "4:5": (768, 960), "1:1": (960, 960)}
CKPTS = (
    "ltx-2.3-22b-distilled-Q4_K_M_light.gguf",
    "ltx-2.3-22b_vae.safetensors",
    "ltx-2.3-22b_audio_vae.safetensors",
    "ltx-2.3-22b-ic-lora-hdr-scene-emb.safetensors",
    "gemma-3-12b-it-qat-q4_0-unquantized",
)
GPU_RESTARTS = 2  # GPU hatasından sonra motor en fazla bu kadar yeniden açılır
GPU_FAULTS = ("CUDA error", "CUDA out of memory", "cudaError", "illegal memory access")  # sidecar/ltx_runner.py ile aynı


def gpu_fault(error: str) -> bool:
    return any(marker in error for marker in GPU_FAULTS)


def installed() -> bool:
    return PYTHON.exists() and RUNNER.exists() and all((WAN2GP / "ckpts" / name).exists() for name in CKPTS)


def size_for(aspect: str) -> tuple[int, int]:
    return SIZES.get(aspect, SIZES["9:16"])


def prompt_with_line(prompt: str, line: str) -> str:
    """LTX konuşmayı tırnak içindeki replikten de okur; replik istemin sonuna eklenir."""
    line = line.strip().replace('"', "'")
    prompt = f"{prompt.strip()} One continuous shot, no cuts."
    return f'{prompt} The speaking character says: "{line}"' if line else prompt


def padded_voice(audio: Path, seconds: float, out: Path) -> Path:
    """Replik, klipte olacağı yere (LEAD sn sonra) yerleştirilir ve klip boyuna sessizlikle uzatılır."""
    out.parent.mkdir(parents=True, exist_ok=True)
    media.run(["-i", str(audio), "-af", f"adelay={int(media.LEAD * 1000)}:all=1,apad=whole_dur={seconds:.3f}",
               "-ac", "1", "-ar", "24000", str(out)])
    return out


def run(items: list[dict], tmp_dir: Path, on_result: Callable[[dict], None],
        should_stop: Callable[[], bool] = lambda: False) -> None:
    """items: id, image, audio (ya da None), prompt, seconds, seed, width, height, out. Sonuç: ok, error.

    GPU hatası (ör. CUDA illegal memory access) süreci bozar; motor yeniden açılır ve kalan kliplerden
    devam edilir. Uzun gece işinde tek bir hata 40 klibi düşürmesin diye (28 Ekim, video 9)."""
    if not installed():
        raise voice.VoiceError("LTX-2.3 kurulu değil (engines\\Wan2GP). API / Motor Ayarları'ndan başka video modeli seç.")
    comfy_process.stop()  # LTX 16 GB RAM'in tamamını istiyor; ComfyUI modelleri RAM'de tutuyor
    pending = list(items)
    faults: dict = {}  # id -> son GPU hatası; yeniden denenecek

    def collect(msg: dict) -> None:
        if not msg.get("ok") and gpu_fault(msg.get("error", "")):
            faults[msg["id"]] = msg
            return
        settled.add(msg["id"])
        on_result(msg)

    with gpu.use("ltx"):
        for attempt in range(GPU_RESTARTS + 1):
            settled: set = set()
            try:
                voice.run_batch(
                    "ltx", {"cli_args": CLI_ARGS, "model_type": MODEL_TYPE, "tmp_dir": str(tmp_dir), "items": pending},
                    collect, should_stop, runner=RUNNER, label="LTX motoru", python=PYTHON, cwd=WAN2GP,
                )
            except voice.VoiceStopped:
                raise
            except voice.VoiceError as exc:  # süreç çöktü: kalanlar yeniden denenir
                if attempt == GPU_RESTARTS:
                    raise
                log.warning("LTX motoru çöktü, yeniden açılıyor: %s", exc)
            pending = [item for item in pending if item["id"] not in settled]
            if not pending:
                return
            if attempt < GPU_RESTARTS:
                log.warning("LTX GPU hatası; motor yeniden açılıyor, kalan %d klip", len(pending))
        last = list(faults.values())[-1]["error"] if faults else "LTX GPU hatası sürdü"
        for item in pending:  # hiç denenemeyenlere de son GPU hatası yazılır
            on_result(faults.get(item["id"]) or {"id": item["id"], "ok": False, "error": last})
