"""ComfyUI HTTP istemcisi ve SDXL iş akışı (API biçimi)."""

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import httpx

CHECKPOINT = "sd_xl_base_1.0.safetensors"
LIGHTNING_LORA = "sdxl_lightning_8step_lora.safetensors"
IPADAPTER_MODEL = "ip-adapter-plus_sdxl_vit-h.safetensors"
CLIP_VISION = "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"
LTX_CHECKPOINT = "ltxv-2b-0.9.8-distilled-fp8.safetensors"
LTX_TEXT_ENCODER = "t5xxl_fp8_e4m3fn_scaled.safetensors"
WAN_MODEL = "Wan2.2-TI2V-5B-Q8_0.gguf"
WAN_TEXT_ENCODER = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
WAN_VAE = "wan2.2_vae.safetensors"
# Hızlı animasyon: FastWan (FastVideo) damıtma LoRA'sı, 4 adımda video (Kijai/WanVideo_comfy, Apache 2.0).
WAN_FAST_LORA = "Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors"
WAN_FAST_FILES = {f"loras/{WAN_FAST_LORA}": 660874456}
# Tam dosya boyutları: yarıda kesilen indirme "kurulu" sayılmasın.
WAN_FILES = {
    f"diffusion_models/{WAN_MODEL}": 5400179040,
    f"text_encoders/{WAN_TEXT_ENCODER}": 6735906897,
    f"vae/{WAN_VAE}": 1409400960,
}
# Sahne görseli: FLUX.1 Kontext dev (GGUF Q4_K_S) + Turbo-Alpha LoRA. Karakteri referans görselinden korur;
# birden çok karakterde her birinin görseli ayrı referans olarak verilir. Lisans ticari olmayan kullanım.
FLUX_MODEL = "flux1-kontext-dev-Q4_K_S.gguf"
FLUX_CLIP_L = "clip_l.safetensors"
FLUX_VAE = "ae.safetensors"
FLUX_TURBO_LORA = "flux1_turbo_alpha.safetensors"
FLUX_FILES = {
    f"diffusion_models/{FLUX_MODEL}": 6797337888,
    f"text_encoders/{FLUX_CLIP_L}": 246144152,
    f"vae/{FLUX_VAE}": 335304388,
    f"loras/{FLUX_TURBO_LORA}": 694082424,
}
FLUX_GUIDANCE = 2.5
CLIENT_ID = f"videostudio-{uuid.uuid4().hex[:8]}"


class ComfyError(Exception):
    """ComfyUI işi çalıştırdı ama hata verdi (ör. bellek yetmedi)."""


class ComfyUnavailable(ComfyError):
    """ComfyUI'a hiç ulaşılamadı."""


class ComfyStopped(ComfyError):
    """İş duraklatıldı veya iptal edildi; ComfyUI'daki iş kesildi."""


@dataclass
class Region:
    """Çok karakterli sahnede bir karakterin dikey şeridi: tarifi ve referansı yalnızca orada etkili olur."""

    prompt: str
    reference: Optional[Path] = None


@dataclass
class ImageJob:
    prompt: str
    negative: str
    width: int
    height: int
    seed: int
    fast: bool = True  # SDXL-Lightning 8 adım
    reference: Optional[Path] = None  # IP-Adapter için karakter referansı
    reference_weight: float = 0.5
    out_width: Optional[int] = None  # verilirse ortadan kırpıp bu boyuta getirir
    out_height: Optional[int] = None
    lora: Optional[str] = None  # karakter LoRA'sı (ComfyUI loras klasöründeki ad)
    lora_strength: float = 0.8
    # Soldan sağa karakter şeritleri. Doluysa reference kullanılmaz; her şeridin kendi referansı olur.
    regions: list[Region] = field(default_factory=list)
    model: str = "sdxl"  # sdxl | flux
    # FLUX: karakter referansları (soldan sağa) ve referansın küçültüleceği boy (megapiksel; küçüğü hızlı).
    references: list[Path] = field(default_factory=list)
    # 23 Ekim ölçümü (RTX 4050, iki karakter, 1344x768): 0.5 MP + 8 adım 122 sn; 0.3 MP + 6 adım 77 sn, gözle fark yok.
    ref_megapixels: float = 0.3
    steps: int = 6


def _request(method: str, url: str, **kwargs) -> httpx.Response:
    try:
        return httpx.request(method, url, timeout=kwargs.pop("timeout", 30), **kwargs)
    except httpx.HTTPError as exc:
        raise ComfyUnavailable(f"ComfyUI'a ulaşılamadı ({url.split('/')[2]}): {exc}") from exc


def is_up(base: str) -> bool:
    try:
        return httpx.get(f"{base}/system_stats", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def has_node(base: str, node: str) -> bool:
    r = _request("GET", f"{base}/object_info/{node}")
    return r.status_code == 200 and node in r.json()


def upload_image(base: str, path: Path) -> str:
    with open(path, "rb") as f:
        r = _request(
            "POST",
            f"{base}/upload/image",
            files={"image": (path.name, f, "image/png")},
            data={"overwrite": "true"},
        )
    if r.status_code != 200:
        raise ComfyError(f"Referans görsel yüklenemedi: {r.text[:200]}")
    return r.json()["name"]


def _ipadapter(wf: dict, key: str, model: list, image_name: str, weight: float, mask: Optional[list] = None) -> list:
    if "ipa_model" not in wf:
        wf["ipa_model"] = {"class_type": "IPAdapterModelLoader", "inputs": {"ipadapter_file": IPADAPTER_MODEL}}
        wf["clip_vision"] = {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": CLIP_VISION}}
    wf[f"{key}_img"] = {"class_type": "LoadImage", "inputs": {"image": image_name}}
    wf[key] = {
        "class_type": "IPAdapterAdvanced",
        "inputs": {
            "model": model,
            "ipadapter": ["ipa_model", 0],
            "image": [f"{key}_img", 0],
            "clip_vision": ["clip_vision", 0],
            "weight": weight,
            # "linear" referansın gri fonunu ve pozunu da kopyalıyor; "weak input" yalnızca karakteri taşıyor.
            "weight_type": "weak input",
            "combine_embeds": "concat",
            "start_at": 0.0,
            "end_at": 1.0,
            "embeds_scaling": "V only",
            **({"attn_mask": mask} if mask else {}),
        },
    }
    return [key, 0]


def strips(width: int, count: int) -> list[tuple[int, int]]:
    """Kareyi soldan sağa eşit şeritlere böler: (x, genişlik)."""
    edges = [round(width * i / count) for i in range(count + 1)]
    return [(edges[i], edges[i + 1] - edges[i]) for i in range(count)]


def build_workflow(job: ImageJob, reference_name: Optional[str], region_refs: Optional[list[Optional[str]]] = None) -> dict:
    wf: dict = {
        "ckpt": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": CHECKPOINT}},
    }
    model, clip = ["ckpt", 0], ["ckpt", 1]
    if job.fast:
        wf["lora"] = {
            "class_type": "LoraLoader",
            "inputs": {"model": model, "clip": clip, "lora_name": LIGHTNING_LORA, "strength_model": 1.0, "strength_clip": 1.0},
        }
        model, clip = ["lora", 0], ["lora", 1]
    if job.lora:
        wf["char_lora"] = {
            "class_type": "LoraLoader",
            "inputs": {
                "model": model, "clip": clip, "lora_name": job.lora,
                "strength_model": job.lora_strength, "strength_clip": job.lora_strength,
            },
        }
        model, clip = ["char_lora", 0], ["char_lora", 1]
    positive = ["pos", 0]
    if job.regions:
        # Tek referans ve tüm tarifler bütün kareye verilince karakterler birbirinin kıyafetini ve rengini
        # alıyor; her karakterin tarifi ve referansı yalnızca kendi şeridine uygulanır.
        refs = region_refs or [None] * len(job.regions)
        wf["mask_bg"] = {"class_type": "SolidMask", "inputs": {"value": 0.0, "width": job.width, "height": job.height}}
        for i, ((x, w), region) in enumerate(zip(strips(job.width, len(job.regions)), job.regions)):
            wf[f"mask{i}_s"] = {"class_type": "SolidMask", "inputs": {"value": 1.0, "width": w, "height": job.height}}
            wf[f"mask{i}"] = {
                "class_type": "MaskComposite",
                "inputs": {"destination": ["mask_bg", 0], "source": [f"mask{i}_s", 0], "x": x, "y": 0, "operation": "add"},
            }
            wf[f"pos{i}"] = {"class_type": "CLIPTextEncode", "inputs": {"text": region.prompt, "clip": clip}}
            wf[f"pos{i}_m"] = {
                "class_type": "ConditioningSetMask",
                "inputs": {"conditioning": [f"pos{i}", 0], "mask": [f"mask{i}", 0], "strength": 1.0, "set_cond_area": "default"},
            }
            wf[f"pos{i}_c"] = {
                "class_type": "ConditioningCombine",
                "inputs": {"conditioning_1": positive, "conditioning_2": [f"pos{i}_m", 0]},
            }
            positive = [f"pos{i}_c", 0]
            if refs[i]:
                model = _ipadapter(wf, f"ipa{i}", model, refs[i], job.reference_weight, [f"mask{i}", 0])
    elif reference_name:
        model = _ipadapter(wf, "ipa", model, reference_name, job.reference_weight)
    sampler = (
        {"steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "sgm_uniform"}
        if job.fast
        else {"steps": 28, "cfg": 6.0, "sampler_name": "dpmpp_2m", "scheduler": "karras"}
    )
    wf.update(
        {
            "pos": {"class_type": "CLIPTextEncode", "inputs": {"text": job.prompt, "clip": clip}},
            "neg": {"class_type": "CLIPTextEncode", "inputs": {"text": job.negative, "clip": clip}},
            "latent": {
                "class_type": "EmptyLatentImage",
                "inputs": {"width": job.width, "height": job.height, "batch_size": 1},
            },
            "sample": {
                "class_type": "KSampler",
                "inputs": {
                    "model": model,
                    "positive": positive,
                    "negative": ["neg", 0],
                    "latent_image": ["latent", 0],
                    "seed": job.seed,
                    "denoise": 1.0,
                    **sampler,
                },
            },
            "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sample", 0], "vae": ["ckpt", 2]}},
        }
    )
    image = ["decode", 0]
    if job.out_width and job.out_height and (job.out_width, job.out_height) != (job.width, job.height):
        wf["fit"] = {
            "class_type": "ImageScale",
            "inputs": {"image": image, "upscale_method": "lanczos", "width": job.out_width, "height": job.out_height, "crop": "center"},
        }
        image = ["fit", 0]
    # PreviewImage geçici klasöre yazar; kalıcı kopyayı uygulama kendi klasörüne alır.
    wf["save"] = {"class_type": "PreviewImage", "inputs": {"images": image}}
    return wf


def _execution_error(entry: dict) -> str:
    for kind, data in entry.get("status", {}).get("messages", []):
        if kind == "execution_error":
            return f"{data.get('node_type', '?')}: {data.get('exception_message', '').strip()}"
    return "bilinmeyen hata"


def build_flux_workflow(job: ImageJob, ref_names: list[str]) -> dict:
    """FLUX.1 Kontext: istem + her karakterin referans görseli (ReferenceLatent zinciri)."""
    wf: dict = {
        "unet": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": FLUX_MODEL}},
        "turbo": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["unet", 0], "lora_name": FLUX_TURBO_LORA, "strength_model": 1.0}},
        "te": {"class_type": "DualCLIPLoader", "inputs": {
            "clip_name1": FLUX_CLIP_L, "clip_name2": LTX_TEXT_ENCODER, "type": "flux", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": FLUX_VAE}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"text": job.prompt, "clip": ["te", 0]}},
    }
    cond = ["pos", 0]
    for i, name in enumerate(ref_names):
        wf[f"ref{i}_img"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        wf[f"ref{i}_sc"] = {"class_type": "ImageScaleToTotalPixels", "inputs": {
            "image": [f"ref{i}_img", 0], "upscale_method": "lanczos", "megapixels": job.ref_megapixels, "resolution_steps": 16}}
        wf[f"ref{i}_lat"] = {"class_type": "VAEEncode", "inputs": {"pixels": [f"ref{i}_sc", 0], "vae": ["vae", 0]}}
        wf[f"ref{i}"] = {"class_type": "ReferenceLatent", "inputs": {"conditioning": cond, "latent": [f"ref{i}_lat", 0]}}
        cond = [f"ref{i}", 0]
    if len(ref_names) > 1:
        # "offset": referanslar yan yana bir tuvalde gibi konumlanır. "index"e göre karakterler birbirinin
        # saçını ve tokasını daha az alıyor (aynı sahnede karşılaştırıldı).
        wf["multi"] = {"class_type": "FluxKontextMultiReferenceLatentMethod", "inputs": {
            "conditioning": cond, "reference_latents_method": "offset"}}
        cond = ["multi", 0]
    wf.update({
        "guidance": {"class_type": "FluxGuidance", "inputs": {"conditioning": cond, "guidance": FLUX_GUIDANCE}},
        "neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["pos", 0]}},
        "latent": {"class_type": "EmptySD3LatentImage", "inputs": {"width": job.width, "height": job.height, "batch_size": 1}},
        "sample": {"class_type": "KSampler", "inputs": {
            "model": ["turbo", 0], "seed": job.seed, "steps": job.steps, "cfg": 1.0, "sampler_name": "euler",
            "scheduler": "simple", "positive": ["guidance", 0], "negative": ["neg", 0], "latent_image": ["latent", 0],
            "denoise": 1.0}},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sample", 0], "vae": ["vae", 0]}},
    })
    image = ["decode", 0]
    if job.out_width and job.out_height and (job.out_width, job.out_height) != (job.width, job.height):
        wf["fit"] = {"class_type": "ImageScale", "inputs": {
            "image": image, "upscale_method": "lanczos", "width": job.out_width, "height": job.out_height, "crop": "center"}}
        image = ["fit", 0]
    wf["save"] = {"class_type": "PreviewImage", "inputs": {"images": image}}
    return wf


def generate(base: str, job: ImageJob, use_ipadapter: bool, timeout: float = 600) -> bytes:
    """Görseli üretir ve PNG baytlarını döndürür."""
    if job.model == "flux":
        names = [upload_image(base, r) for r in job.references]
        return run(base, build_flux_workflow(job, names), "flux", timeout)[0]
    reference_name = upload_image(base, job.reference) if (job.reference and use_ipadapter and not job.regions) else None
    region_refs = [upload_image(base, r.reference) if (r.reference and use_ipadapter) else None for r in job.regions]
    return run(base, build_workflow(job, reference_name, region_refs), "sdxl", timeout)[0]


_family: str | None = None


def run(
    base: str, workflow: dict, family: str, timeout: float, should_stop: Callable[[], bool] = lambda: False
) -> tuple[bytes, dict]:
    """İş akışını çalıştırır; "save" düğümünün ilk çıktısını (baytlar, dosya bilgisi) döndürür.

    family: model ailesi (sdxl, ltxv). Aile değişince önceki modeller boşaltılır; SDXL, LTX ve T5
    birlikte 16 GB RAM'e sığmıyor. should_stop doğru dönerse iş ComfyUI'da kesilir.
    """
    global _family
    if _family != family:
        free_memory(base)
    _family = family
    r = _request(
        "POST",
        f"{base}/prompt",
        json={"prompt": workflow, "client_id": CLIENT_ID},
    )
    if r.status_code != 200:
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        detail = body.get("error", {}).get("message") or r.text[:300]
        nodes = "; ".join(
            f"{n}: {e['message']}" for n, v in body.get("node_errors", {}).items() for e in v.get("errors", [])
        )
        raise ComfyError(f"ComfyUI işi reddetti: {detail} {nodes}".strip())
    prompt_id = r.json()["prompt_id"]

    end = time.time() + timeout
    while time.time() < end:
        time.sleep(1)
        if should_stop():
            cancel(base, prompt_id)
            raise ComfyStopped("durduruldu")
        history = _request("GET", f"{base}/history/{prompt_id}").json()
        entry = history.get(prompt_id)
        if not entry:
            continue
        if entry.get("status", {}).get("status_str") == "error":
            raise ComfyError(_execution_error(entry))
        images = entry.get("outputs", {}).get("save", {}).get("images", [])
        if not images and entry.get("status", {}).get("completed"):
            raise ComfyError("ComfyUI çıktı döndürmedi")
        if images:
            img = images[0]
            view = _request(
                "GET",
                f"{base}/view",
                params={"filename": img["filename"], "subfolder": img.get("subfolder", ""), "type": img.get("type", "output")},
                timeout=120,
            )
            if view.status_code != 200:
                raise ComfyError("Üretilen dosya indirilemedi")
            return view.content, img
    cancel(base, prompt_id)
    raise ComfyError(f"ComfyUI işi {int(timeout)} saniyede bitmedi")


def cancel(base: str, prompt_id: str) -> None:
    _request("POST", f"{base}/queue", json={"delete": [prompt_id]})
    _request("POST", f"{base}/interrupt")


def free_memory(base: str) -> None:
    """Modelleri ekran kartından boşaltır; iş bitince oyun vb. için VRAM'i geri verir."""
    try:
        httpx.post(f"{base}/free", json={"unload_models": True, "free_memory": True}, timeout=10)
    except httpx.HTTPError:
        pass
