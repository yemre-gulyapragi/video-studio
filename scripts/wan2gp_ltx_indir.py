"""Wan2GP icin LTX-2.3 distilled (GGUF Q4_K_M) dosyalarini indirir.

Kaldigi yerden devam eder (curl -C -), bitince SHA256 kontrol eder.
Kucuk dosyalar once iner. Kullanim: python scripts/wan2gp_ltx_indir.py
"""
import hashlib
import json
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

REPO = "DeepBeepMeep/LTX-2"
CKPTS = Path(__file__).resolve().parent.parent / "engines" / "Wan2GP" / "ckpts"
GEMMA = "gemma-3-12b-it-qat-q4_0-unquantized"

FILES = [
    "ltx-2.3-22b_audio_vae.safetensors",
    "ltx-2.3-22b_vocoder.safetensors",
    "ltx-2.3-temporal-upscaler-x2-1.0.safetensors",
    "ltx-2.3-spatial-upscaler-x2-1.1.safetensors",
    "ltx-2.3-22b_vae.safetensors",
    "ltx-2.3-22b_text_embedding_projection.safetensors",
    "ltx-2.3-22b_embeddings_connector.safetensors",
] + [f"{GEMMA}/{n}" for n in (
    "added_tokens.json", "chat_template.json", "config_light.json", "generation_config.json",
    "preprocessor_config.json", "processor_config.json", "special_tokens_map.json",
    "tokenizer.json", "tokenizer.model", "tokenizer_config.json",
)] + [
    "ltx-2.3-22b-distilled-Q4_K_M_light.gguf",
    f"{GEMMA}/{GEMMA}_quanto_bf16_int8.safetensors",
]


def info(paths):
    data = urllib.parse.urlencode([("paths", p) for p in paths] + [("expand", "true")]).encode()
    url = f"https://huggingface.co/api/models/{REPO}/paths-info/main"
    with urllib.request.urlopen(urllib.request.Request(url, data=data)) as r:
        return {f["path"]: f for f in json.load(r)}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 24), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    meta = info(FILES)
    toplam = sum(meta[p]["size"] for p in FILES)
    print(f"Toplam {toplam / 1e9:.1f} GB, {len(FILES)} dosya", flush=True)
    for p in FILES:
        m = meta[p]
        dest = CKPTS / p
        dest.parent.mkdir(parents=True, exist_ok=True)
        ok_marker = dest.with_name(dest.name + ".ok")
        if ok_marker.exists() and dest.exists() and dest.stat().st_size == m["size"]:
            continue
        url = f"https://huggingface.co/{REPO}/resolve/main/{p}"
        for _ in range(50):
            if dest.exists() and dest.stat().st_size >= m["size"]:
                break
            subprocess.run(["curl", "-L", "-s", "-C", "-", "--retry", "20", "--retry-delay", "5",
                            "-o", str(dest), url])
        if dest.stat().st_size != m["size"]:
            sys.exit(f"HATA boyut: {p}")
        if "lfs" in m:
            if sha256(dest) != m["lfs"]["oid"]:
                dest.unlink()
                sys.exit(f"HATA SHA256 (dosya silindi, tekrar calistir): {p}")
        ok_marker.write_text("ok")
        print(f"tamam: {p} ({m['size'] / 1e9:.2f} GB)", flush=True)
    print("HEPSI TAMAM", flush=True)


if __name__ == "__main__":
    main()
