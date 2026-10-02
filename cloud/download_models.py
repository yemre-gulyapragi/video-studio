"""Bulut imajının modellerini indirir (Docker derlemesinde bir kere çalışır; yarım kalanı sürdürür).

Kullanım:  python download_models.py --comfy /opt/comfy/ComfyUI --voice /opt/voice/models --sdxl-config /opt/models/sdxl-config

Bulutta sahne görseli üretilmez (görseller laptopta onaylanır); bu yüzden IP-Adapter ve Lightning
inmez. Video için LTX-Video + T5, LoRA eğitimi için SDXL base ve ağırlıksız diffusers yapılandırması,
ses/altyazı/dudak için backend/sidecar/models.json'daki sabit sürümler iner.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from comfyui_kur import HF, MODELS, download, log  # noqa: E402

CLOUD_MODELS = ("sd_xl_base_1.0.safetensors", "ltxv-2b-0.9.8-distilled-fp8.safetensors", "t5xxl_fp8_e4m3fn_scaled.safetensors")
VOICE_MANIFEST = ROOT / "backend" / "sidecar" / "models.json"
SDXL_REPO = "stabilityai/stable-diffusion-xl-base-1.0"
SDXL_REVISION = "462165984030d82259a11f4367a4eed129e94a7b"
SDXL_CONFIG_FILES = [
    "model_index.json",
    "scheduler/scheduler_config.json",
    "text_encoder/config.json",
    "text_encoder_2/config.json",
    "unet/config.json",
    "vae/config.json",
    *(f"{tok}/{name}" for tok in ("tokenizer", "tokenizer_2")
      for name in ("merges.txt", "special_tokens_map.json", "tokenizer_config.json", "vocab.json")),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--comfy", required=True, help="ComfyUI klasörü (içinde models/)")
    parser.add_argument("--voice", required=True, help="ses modelleri klasörü (VS_VOICE_DIR/models)")
    parser.add_argument("--sdxl-config", required=True)
    a = parser.parse_args()
    for url, rel in MODELS:
        if Path(rel).name in CLOUD_MODELS:
            download(url, Path(a.comfy) / rel)
    for spec in json.loads(VOICE_MANIFEST.read_text(encoding="utf-8")).values():
        for name, size in spec["files"].items():
            dest = Path(a.voice) / spec["dir"] / name
            download(f"{HF}/{spec['repo']}/resolve/{spec['revision']}/{name}", dest)
            if dest.stat().st_size != size:
                raise SystemExit(f"Boyut tutmuyor: {dest} ({dest.stat().st_size} != {size})")
    for name in SDXL_CONFIG_FILES:
        download(f"{HF}/{SDXL_REPO}/resolve/{SDXL_REVISION}/{name}", Path(a.sdxl_config) / name)
    log("modeller tamam")


if __name__ == "__main__":
    main()
