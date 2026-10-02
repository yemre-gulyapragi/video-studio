"""SDXL karakter LoRA eğitimi (bulut, Faz 8). diffusers + peft (Apache 2.0).

Kullanım:
  python train_lora.py --images DIR --caption "vschar3, young woman, red hair" --out lora.safetensors \
      --checkpoint sd_xl_base_1.0.safetensors --config sdxl-config [--steps N] [--rank 16]

Yalnızca UNet'in dikkat katmanları (to_q, to_k, to_v, to_out.0) eğitilir. Latentler ve metin
gömmeleri bir kere hesaplanır; görseller oranı korunarak 64'ün katı kovalara kırpılır, aynalı
kopyası da kullanılır. Çıktı ComfyUI'ın okuduğu kohya biçimindedir (lora_unet_*, lora_down,
lora_up, alpha). İlerleme `@@ {json}` satırlarıyla yazılır.
"""

import argparse
import json
import math
import random
import sys
import traceback
from pathlib import Path

TARGETS = ["to_q", "to_k", "to_v", "to_out.0"]
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
NOISE_OFFSET = 0.03
WARMUP = 50


def emit(msg: dict) -> None:
    print("@@ " + json.dumps(msg, ensure_ascii=False), flush=True)


def progress(stage: str, value: float, **extra) -> None:
    emit({"type": "progress", "stage": stage, "progress": round(value, 4), **extra})


def default_steps(images: int) -> int:
    return int(min(1500, max(600, 150 * images)))


def bucket(width: int, height: int, area: int) -> tuple[int, int]:
    """Oranı koruyan, alanı yaklaşık `area` olan, kenarları 64'ün katı boyut."""
    scale = math.sqrt(area / (width * height))
    return max(64, int(width * scale) // 64 * 64), max(64, int(height * scale) // 64 * 64)


def load_image(path: Path, resolution: int):
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    bw, bh = bucket(img.width, img.height, resolution * resolution)
    scale = max(bw / img.width, bh / img.height)
    img = img.resize((max(bw, round(img.width * scale)), max(bh, round(img.height * scale))), Image.LANCZOS)
    left, top = (img.width - bw) // 2, (img.height - bh) // 2
    return img.crop((left, top, left + bw, top + bh))


def kohya(state: dict, alpha: float) -> dict:
    """peft anahtarları (<modül>.lora_A.weight) → kohya (lora_unet_<modül>.lora_down.weight)."""
    import torch

    out = {}
    for key, value in state.items():
        module, kind = key.rsplit(".lora_", 1)
        name = "lora_unet_" + module.replace(".", "_")
        part = "lora_down" if kind.startswith("A") else "lora_up"
        out[f"{name}.{part}.weight"] = value.detach().to("cpu", torch.float16).contiguous()
        out[f"{name}.alpha"] = torch.tensor(float(alpha), dtype=torch.float16)
    return out


def train(a: argparse.Namespace) -> None:
    import numpy as np
    import torch
    import torch.nn.functional as F
    from diffusers import DDPMScheduler, StableDiffusionXLPipeline
    from peft import LoraConfig
    from peft.utils import get_peft_model_state_dict
    from PIL import ImageOps
    from safetensors.torch import save_file

    paths = sorted(p for p in Path(a.images).iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)
    if not paths:
        raise RuntimeError("Eğitim görseli yok")
    steps = a.steps or default_steps(len(paths))
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.bfloat16 if device == "cuda" and torch.cuda.is_bf16_supported() else torch.float32
    random.seed(a.seed)
    torch.manual_seed(a.seed)

    progress("yukleme", 0.01)
    pipe = StableDiffusionXLPipeline.from_single_file(
        a.checkpoint, config=a.config, torch_dtype=dtype, local_files_only=True
    )

    progress("hazirlik", 0.03)
    samples = []
    vae = pipe.vae.to(device, dtype=torch.float32)  # SDXL VAE yarım hassasiyette NaN verebiliyor
    with torch.no_grad():
        for path in paths:
            img = load_image(path, a.resolution)
            for flip in (False, True):
                im = ImageOps.mirror(img) if flip else img
                x = torch.from_numpy(np.asarray(im, dtype=np.float32) / 127.5 - 1).permute(2, 0, 1)[None]
                latent = vae.encode(x.to(device)).latent_dist.sample() * vae.config.scaling_factor
                time_ids = torch.tensor([[im.height, im.width, 0, 0, im.height, im.width]], dtype=dtype)
                samples.append((latent.to("cpu", dtype), time_ids))
    vae.to("cpu")
    pipe.text_encoder.to(device)
    pipe.text_encoder_2.to(device)
    with torch.no_grad():
        embeds, _, pooled, _ = pipe.encode_prompt(
            a.caption, device=device, num_images_per_prompt=1, do_classifier_free_guidance=False
        )
    embeds, pooled = embeds.to(dtype), pooled.to(dtype)
    pipe.text_encoder.to("cpu")
    pipe.text_encoder_2.to("cpu")
    if device == "cuda":
        torch.cuda.empty_cache()

    unet = pipe.unet
    unet.requires_grad_(False)
    unet.to(device, dtype=dtype)
    unet.add_adapter(LoraConfig(r=a.rank, lora_alpha=a.rank, init_lora_weights="gaussian", target_modules=TARGETS))
    params = [p for p in unet.parameters() if p.requires_grad]
    for p in params:
        p.data = p.data.float()  # eğitilen ağırlıklar tam hassasiyette kalır
    unet.enable_gradient_checkpointing()
    unet.train()
    optimizer = torch.optim.AdamW(params, lr=a.lr, weight_decay=1e-2)
    noise_sched = DDPMScheduler.from_config(pipe.scheduler.config)

    for step in range(steps):
        for group in optimizer.param_groups:
            group["lr"] = a.lr * min(1.0, (step + 1) / WARMUP)
        latent, time_ids = random.choice(samples)
        latent = latent.to(device)
        noise = torch.randn_like(latent)
        noise = noise + NOISE_OFFSET * torch.randn(1, latent.shape[1], 1, 1, device=device, dtype=latent.dtype)
        t = torch.randint(0, noise_sched.config.num_train_timesteps, (1,), device=device).long()
        noisy = noise_sched.add_noise(latent, noise, t)
        with torch.autocast(device_type="cuda", dtype=dtype, enabled=device == "cuda"):
            pred = unet(
                noisy, t, encoder_hidden_states=embeds,
                added_cond_kwargs={"text_embeds": pooled, "time_ids": time_ids.to(device)},
            ).sample
        loss = F.mse_loss(pred.float(), noise.float())
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        optimizer.step()
        optimizer.zero_grad(set_to_none=True)
        if step % 10 == 0 or step == steps - 1:
            progress("egitim", 0.05 + 0.93 * (step + 1) / steps, step=step + 1, steps=steps, loss=round(loss.item(), 5))

    state = kohya(get_peft_model_state_dict(unet), a.rank)
    save_file(state, a.out, metadata={
        "ss_network_module": "networks.lora",
        "ss_network_dim": str(a.rank),
        "ss_network_alpha": str(a.rank),
        "ss_base_model_version": "sdxl_base_v1-0",
        "ss_steps": str(steps),
        "videostudio_caption": a.caption,
    })
    progress("bitti", 1.0, steps=steps, images=len(paths))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--images", required=True)
    parser.add_argument("--caption", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--config", required=True, help="SDXL diffusers yapılandırma klasörü (ağırlıksız)")
    parser.add_argument("--steps", type=int, default=0, help="0: görsel sayısına göre 600-1500")
    parser.add_argument("--rank", type=int, default=16)
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--resolution", type=int, default=1024)
    parser.add_argument("--seed", type=int, default=42)
    try:
        train(parser.parse_args())
    except Exception as exc:
        traceback.print_exc()
        emit({"type": "error", "message": f"LoRA eğitimi başarısız: {exc}"[:1000]})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
