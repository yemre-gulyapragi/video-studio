"""ComfyUI (taşınabilir), Faz 3 görsel ve Faz 5 video modellerini indirir. Yarım kalan indirmeye kaldığı yerden devam eder.

Kullanım:  .venv\\Scripts\\python.exe scripts\\comfyui_kur.py
"""

import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
ENGINES = ROOT / "engines"
PORTABLE = ENGINES / "ComfyUI_windows_portable"
COMFY = PORTABLE / "ComfyUI"

# cu126 paketi: 546 serisi NVIDIA sürücüsüyle çalışır (cu130 daha yeni sürücü ister).
COMFY_URL = "https://github.com/comfyanonymous/ComfyUI/releases/latest/download/ComfyUI_windows_portable_nvidia_cu126.7z"
HF = "https://huggingface.co"

# (url, hedef) — lisanslar: SDXL ve Lightning OpenRAIL++-M, IP-Adapter Apache 2.0, CLIP-ViT-H MIT.
MODELS = [
    (f"{HF}/stabilityai/stable-diffusion-xl-base-1.0/resolve/main/sd_xl_base_1.0.safetensors",
     "models/checkpoints/sd_xl_base_1.0.safetensors"),
    (f"{HF}/ByteDance/SDXL-Lightning/resolve/main/sdxl_lightning_8step_lora.safetensors",
     "models/loras/sdxl_lightning_8step_lora.safetensors"),
    (f"{HF}/h94/IP-Adapter/resolve/main/sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors",
     "models/ipadapter/ip-adapter-plus_sdxl_vit-h.safetensors"),
    (f"{HF}/h94/IP-Adapter/resolve/main/models/image_encoder/model.safetensors",
     "models/clip_vision/CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"),
    # Faz 5, görselden video. LTX-Video 2B 0.9.8 distilled fp8: LTXV Open Weights License 0.X (yıllık geliri
    # 10 milyon doların altındakilere ticari dahil ücretsiz; içeriğin yapay zeka ile üretildiği belirtilmeli).
    # Metin kodlayıcı T5 v1.1 XXL fp8: Apache 2.0.
    (f"{HF}/Lightricks/LTX-Video/resolve/8984fa25007f376c1a299016d0957a37a2f797bb/ltxv-2b-0.9.8-distilled-fp8.safetensors",
     "models/checkpoints/ltxv-2b-0.9.8-distilled-fp8.safetensors"),
    (f"{HF}/comfyanonymous/flux_text_encoders/resolve/6af2a98e3f615bdfa612fbd85da93d1ed5f69ef5/t5xxl_fp8_e4m3fn_scaled.safetensors",
     "models/text_encoders/t5xxl_fp8_e4m3fn_scaled.safetensors"),
    # Kaliteli video: Wan 2.2 TI2V 5B, Apache 2.0. 6 GB / 16 GB'a sığsın diye GGUF Q8 (kalitesi fp16'ya çok
    # yakın); metin kodlayıcı umT5 XXL fp8 ve Wan 2.2 VAE, Apache 2.0.
    (f"{HF}/QuantStack/Wan2.2-TI2V-5B-GGUF/resolve/57437632ddd08bdcbd1508c866aa22e126ed51d2/Wan2.2-TI2V-5B-Q8_0.gguf",
     "models/diffusion_models/Wan2.2-TI2V-5B-Q8_0.gguf"),
    (f"{HF}/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
     "models/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
    (f"{HF}/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors",
     "models/vae/wan2.2_vae.safetensors"),
    # Hızlı animasyon: FastWan damıtma LoRA'sı (4 adım), Apache 2.0.
    (f"{HF}/Kijai/WanVideo_comfy/resolve/aa54e51f027c19a1baaef63a1c712461b74f95f0/FastWan/Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors",
     "models/loras/Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors"),
    # Sahne görseli: FLUX.1 Kontext dev GGUF Q4_K_S (FLUX.1 [dev] Non-Commercial License), FLUX VAE ve CLIP-L,
    # Turbo-Alpha 8 adım LoRA (alimama-creative, Apache 2.0 değil: FLUX dev türevi). Metin kodlayıcı T5 yukarıda.
    (f"{HF}/QuantStack/FLUX.1-Kontext-dev-GGUF/resolve/2d083027732f81e5548620b57ac47da22d30aa5a/flux1-kontext-dev-Q4_K_S.gguf",
     "models/diffusion_models/flux1-kontext-dev-Q4_K_S.gguf"),
    (f"{HF}/Comfy-Org/Lumina_Image_2.0_Repackaged/resolve/main/split_files/vae/ae.safetensors",
     "models/vae/ae.safetensors"),
    (f"{HF}/comfyanonymous/flux_text_encoders/resolve/6af2a98e3f615bdfa612fbd85da93d1ed5f69ef5/clip_l.safetensors",
     "models/text_encoders/clip_l.safetensors"),
    (f"{HF}/alimama-creative/FLUX.1-Turbo-Alpha/resolve/7b29bf041b413949089d78b826a5c9726e3c8e50/diffusion_pytorch_model.safetensors",
     "models/loras/flux1_turbo_alpha.safetensors"),
]
IPADAPTER_NODE = "https://github.com/cubiq/ComfyUI_IPAdapter_plus"
GGUF_NODE = "https://github.com/city96/ComfyUI-GGUF"
GGUF_NODE_REVISION = "6ea2651e7df66d7585f6ffee804b20e92fb38b8a"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def fetch(url: str, part: Path, start: int = 0, end: int | None = None, quiet: bool = False) -> None:
    """[start, end] aralığını part dosyasına indirir; part'ta olanın devamından başlar."""
    name = part.name
    for attempt in range(1, 9):
        done = part.stat().st_size if part.exists() else 0
        if end is not None and start + done > end:
            return
        headers = {"Range": f"bytes={start + done}-{'' if end is None else end}"} if (done or start or end) else {}
        try:
            with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=60) as r:
                if r.status_code == 416:  # zaten tamamı inmiş
                    return
                r.raise_for_status()
                if headers and r.status_code != 206:
                    if start or end is not None:
                        raise SystemExit(f"Sunucu parçalı indirmeyi desteklemiyor: {url}")
                    done = 0
                total = done + int(r.headers.get("content-length", 0))
                last = time.time()
                with open(part, "ab" if done else "wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
                        done += len(chunk)
                        if not quiet and time.time() - last > 15:
                            log(f"{name}: {done / 1e9:.2f} / {total / 1e9:.2f} GB")
                            last = time.time()
            return
        except httpx.HTTPError as exc:
            log(f"{name}: deneme {attempt} başarısız ({exc}); tekrar deneniyor")
            time.sleep(5 * attempt)
    raise SystemExit(f"İndirilemedi: {url}")


def download(url: str, dest: Path) -> None:
    if dest.exists():
        log(f"var: {dest.name}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    fetch(url, part)
    part.rename(dest)
    log(f"indi: {dest.name} ({dest.stat().st_size / 1e9:.2f} GB)")


def download_segmented(url: str, dest: Path, segments: int = 24) -> None:
    """GitHub sürüm dosyaları bağlantı başına yavaş; kalan kısmı paralel parçalarla indirir."""
    if dest.exists():
        log(f"var: {dest.name}")
        return
    part = dest.with_suffix(dest.suffix + ".part")
    with httpx.stream("GET", url, headers={"Range": "bytes=0-0"}, follow_redirects=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers["content-range"].split("/")[1])
    prefix = part.stat().st_size if part.exists() else 0
    step = -(-(total - prefix) // segments)
    pieces = [
        (dest.with_suffix(f"{dest.suffix}.part{i:02d}"), s, min(s + step, total) - 1)
        for i, s in enumerate(range(prefix, total, step))
    ]
    log(f"{dest.name}: {total / 1e9:.2f} GB, {len(pieces)} parça paralel iniyor")

    def progress() -> None:
        while not stop:
            time.sleep(15)
            got = prefix + sum(p.stat().st_size for p, _, _ in pieces if p.exists())
            log(f"{dest.name}: {got / 1e9:.2f} / {total / 1e9:.2f} GB")

    stop = False
    with ThreadPoolExecutor(max_workers=len(pieces) + 1) as pool:
        pool.submit(progress)
        futures = [pool.submit(fetch, url, p, s, e, True) for p, s, e in pieces]
        try:
            for f in futures:
                f.result()
        finally:
            stop = True
    with open(part, "ab") as out:
        for p, s, e in pieces:
            if p.stat().st_size != e - s + 1:
                raise SystemExit(f"Parça eksik: {p.name}; betiği yeniden çalıştır")
            with open(p, "rb") as f:
                shutil.copyfileobj(f, out, 1 << 24)
    if part.stat().st_size != total:
        raise SystemExit("Birleştirilen dosya boyutu tutmuyor; .part dosyalarını silip yeniden çalıştır")
    for p, _, _ in pieces:
        p.unlink()
    part.rename(dest)
    log(f"indi: {dest.name} ({total / 1e9:.2f} GB)")


def install_comfy() -> None:
    if (COMFY / "main.py").exists():
        return
    archive = ENGINES / "ComfyUI_windows_portable.7z"
    download_segmented(COMFY_URL, archive)
    log("arşiv açılıyor (birkaç dakika)")
    subprocess.run(["tar", "-xf", str(archive), "-C", str(ENGINES)], check=True)
    archive.unlink()


def main() -> None:
    ENGINES.mkdir(exist_ok=True)
    # Modeller ayrı klasöre değil, açılacak ComfyUI ağacına iner; arşiv açılınca yerlerinde kalırlar.
    with ThreadPoolExecutor(max_workers=len(MODELS) + 1) as pool:
        futures = [pool.submit(install_comfy)] + [pool.submit(download, url, COMFY / rel) for url, rel in MODELS]
        for f in futures:
            f.result()
    node = COMFY / "custom_nodes" / "ComfyUI_IPAdapter_plus"
    if not node.exists():
        if not shutil.which("git"):
            raise SystemExit("IP-Adapter düğümü için git gerekli")
        subprocess.run(["git", "clone", "--depth", "1", IPADAPTER_NODE, str(node)], check=True)
        log("IP-Adapter düğümü kuruldu")
    gguf = COMFY / "custom_nodes" / "ComfyUI-GGUF"
    if not gguf.exists():
        if not shutil.which("git"):
            raise SystemExit("GGUF düğümü için git gerekli")
        subprocess.run(["git", "clone", GGUF_NODE, str(gguf)], check=True)
        subprocess.run(["git", "-C", str(gguf), "checkout", "-q", GGUF_NODE_REVISION], check=True)
        python = COMFY.parent / "python_embeded" / "python.exe"
        subprocess.run([str(python), "-m", "pip", "install", "-q", "--no-warn-script-location", "gguf>=0.13.0"], check=True)
        log("GGUF düğümü kuruldu")
    log("TAMAM")


if __name__ == "__main__":
    sys.exit(main())
