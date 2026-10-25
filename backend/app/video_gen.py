"""Görselden video (Faz 5): Wan 2.2 TI2V 5B (kaliteli) veya LTX-Video 2B 0.9.8 distilled (hızlı), ComfyUI üzerinden.

Klip onaylı sahne görselinden başlar, böylece karakter storyboard'daki gibi kalır. 6 GB'ta düşük
çözünürlükte üretilir, FFmpeg ile final boyuta büyütülür. Uzun sahne birkaç parçada üretilir;
her parça öncekinin son karesinden devam eder.
Lisans: LTXV Open Weights License 0.X. Yıllık geliri 10 milyon doların altındakiler için ticari
dahil ücretsiz; üretilen içeriğin yapay zeka ile üretildiği belirtilmeli (çıktı klasöründe yazılır).
Wan 2.2: Apache 2.0. 6 GB / 16 GB'a sığsın diye GGUF Q8; LTX'ten çok daha yavaş ama hareketi belirgin daha iyi.
"""

import json
import logging
import math
from collections.abc import Callable
from pathlib import Path

from sqlmodel import Session, select

from app import comfy, comfy_process, gemini, gpu, imaging, media, voice
from app.db import DATA_DIR, UPLOAD_DIR, engine
from app.models import Scene, Video, Workflow
from app.routers.settings import read_all
from app.validation import workflow_characters

log = logging.getLogger("videostudio.video")

# Distilled modelin kendi zaman çizelgesi (Lightricks ltxv-2b-0.9.6/0.9.8-distilled yapılandırması).
SIGMAS = "1.0, 0.9937, 0.9875, 0.9812, 0.975, 0.9094, 0.725, 0.4219, 0.0"
GEN_FPS = 24
MAX_FRAMES = 193  # parça başına 8 sn; daha uzunu 6 GB'ta yavaşlıyor ve hareket bozuluyor
# Üretim boyutu (32'nin katı). Final boyuta FFmpeg büyütür. RTX 4050 6 GB ölçümü: 576x1024'te 161 kare
# ~67 sn. 704x1248 belleğe sığıyor (5.2 GB) ama 2B model o boyda çizgi karakterin başını çoğaltıyor.
SIZES = {"9:16": (576, 1024), "16:9": (1024, 576), "4:5": (640, 800), "1:1": (704, 704)}
NEGATIVE = "worst quality, inconsistent motion, blurry, jittery, distorted, deformed face, text, watermark"
TIMEOUT = 3600

# Wan 2.2 TI2V 5B: 24 fps, kare sayısı 4k+1, parça başına en çok 121 kare (5 sn; modelin eğitildiği uzunluk).
WAN_MAX_FRAMES = 121
# Üretim boyutu (32'nin katı), modelin kendi 720p boyu. RTX 4050 6 GB / 16 GB ölçümü: 1280x704, 121 kare ~20 dk;
# kart %99 çalışıyor, RAM'de ~1 GB boş kalıyor.
WAN_SIZES = {"9:16": (704, 1280), "16:9": (1280, 704), "4:5": (768, 960), "1:1": (960, 960)}
WAN_STEPS = 20
WAN_CFG = 5.0
WAN_SHIFT = 8.0
WAN_NEGATIVE = (
    "blurry, low quality, jpeg artifacts, static, frozen, deformed, disfigured, extra limbs, fused fingers, "
    "bad hands, morphing, flicker, duplicate character, text, subtitles, watermark"
)
WAN_TIMEOUT = 4 * 3600
# Hızlı animasyon (FastWan LoRA). RTX 4050 6 GB ölçümü (24 Ekim): 1280x704, 121 kare, 4 adım ~5 dk; karakter
# konuşur gibi ağız, el ve baş hareketi yapıyor, bozulma yok. MuseTalk çizgi yüzü bozduğu için dudak senkronu yok.
WAN_FAST_STEPS = 4
WAN_FAST_CFG = 1.0
WAN_FAST_SAMPLER = "lcm"
WAN_FAST_STRETCH = 1.35  # klip çekimden kısaysa en çok bu kadar yavaşlatılır (son kare donmasın); fazlası yeni parça
MODELS = {
    "ltx23": "LTX-2.3 konuşan animasyon, dudak senkronlu (önerilen)",
    "wan_hizli": "Wan 2.2 5B hızlı animasyon",
    "wan": "Wan 2.2 5B (kaliteli, çok yavaş)",
    "ltx": "LTX-Video 2B (hızlı)",
}
STATUS_KEY = {"ltx23": "ltx23", "wan_hizli": "wan_hizli", "wan": "wan", "ltx": "ltxv"}
TALKING_MODELS = ("wan_hizli", "ltx23")  # konuşmayı video modeli çizer; ayrıca dudak senkronu yapılmaz
WAN_FAMILY = ("wan", "wan_hizli")

PROMPT_SYSTEM = """You write prompts for {model_name}, an image-to-video model. The first frame is the given still image; the prompt describes what happens next. Output English only.
- Each scene's first frame is attached as an image (scenes[].image is its position among the attached images). Describe only what is visible in that image: only the characters you can actually see, with the clothes and colors they have in the image. Never mention a listed character who is not visible in the image, not even as someone looked at or talked to; the model would cut to a new shot to show them. image_prompt is only what was requested for the image: where it disagrees with the image, follow the image.
- scenes[].prompt: one paragraph, 40-90 words, chronological, present tense. Start with the main action in one sentence, then specific movements and gestures, then character and background details as they appear in the image, then the camera, then lighting and mood.
{motion_rules}- scenes[].motion, when given, is the body movement the script asks for; make it the main action.
- Keep the same characters, place and framing. No new characters.
{speaking_rule}
- Never mention text, letters, signs, captions or subtitles.
- Refer to characters with short nouns ("the girl", "the owl"); use the given appearance tags for their looks.
- No art-style words; the style is given and must be kept as is."""
SPEAKING_STILL = """- If the scene has a speaking character, the camera is static and that character stays in place facing the camera, the whole face visible the entire time, with small natural head movements and a relaxed, gently closed mouth (lip sync is added afterwards). Never describe talking, speech, words, voices or sound: the model then draws fake subtitles."""
SPEAKING_TALK = """- If the scene has a speaking character, that character talks the whole time: the mouth opens and closes naturally as if speaking, with a matching facial expression, small head movements and hand gestures; the face stays clearly visible, turned toward the camera or the listener. The listener reacts (nods, smiles, looks at the speaker). Write only "talks" or "speaks"; never quote words and never mention voices, sound, text or subtitles. The camera is static."""
LTX_MOTION = """- Keep motion small and slow. Characters stay where they are in the image: no jumping, running, bending down, crouching, walking toward or away from the camera, turning around, spinning or leaving the frame. Good motion: nodding, blinking, a head tilt, ears, hair, clothes and tails moving, a small hand or paw gesture, background elements like rain, leaves or water moving. Large motion makes this model deform the characters.
- Camera: "The camera is static" or "a very slow, subtle push-in"; a slow pan only if the camera note asks for it. Never pull back, zoom out, orbit or cut.
"""
WAN_MOTION = """- Natural, lively, expressive motion that fits the scene: gestures, walking a few steps, picking things up, turning the head, reacting to each other, clear facial expressions. Describe the motion concretely and in order. Characters stay in the frame and keep their look; no fast spinning, no flips, no leaving the frame.
- Camera: follow the camera note with a smooth, motivated move (slow push-in, gentle pan or tracking); "The camera is static" if the note asks for none. Never cut to a new shot.
"""
# LTX-2.3: büyük hareket ya da görsele uymayan istem kesmeye ve donmaya yol açıyor (25 Ekim "My ball" denemesi:
# 2 sn donuk, ani sıçrama, yine donuk). Tek kesintisiz çekim, yerinde konuşma ve jest istenir.
LTX23_MOTION = """- One continuous shot: no cuts, no scene change, no new objects. Everything stays exactly as in the image: who holds what, where each person, animal and object is. Never describe an object somewhere it is not in the image.
- Characters stay in their places and act: they talk with clear mouth movement, show the emotion on the face, turn the head, gesture with hands and arms, lean, nod; the listener reacts. If the image shows a pose in the middle of a movement (running, jumping, falling), continue it smoothly for a moment and then settle; never jump to a different pose.
- Camera: "The camera is static" or a very slow push-in.
"""
IMAGE_SIDE = 768  # Gemini'ye giden sahne görselinin uzun kenarı
TEXT_RUNNER = voice.RUNNER.parent / "text_runner.py"
TEXT_RETRIES = 2  # kareye uydurma altyazı çizilen parça en çok bu kadar kez başka tohumla yeniden üretilir


def current_model() -> str:
    with Session(engine) as session:
        model = read_all(session)["video_model"]
    return model if model in MODELS else "ltx23"


def prompt_system(model: str) -> str:
    if model == "ltx23":
        name, rules = "LTX-2.3", LTX23_MOTION
    else:
        name, rules = ("Wan 2.2", WAN_MOTION) if model in WAN_FAMILY else ("LTX-Video, a small model", LTX_MOTION)
    speaking = SPEAKING_TALK if model in TALKING_MODELS else SPEAKING_STILL
    return PROMPT_SYSTEM.replace("{model_name}", name).replace("{motion_rules}", rules).replace("{speaking_rule}", speaking)


def frames_for(seconds: float, model: str = "ltx") -> list[int]:
    """Sahne süresi için parça kare sayıları (LTX 8k+1, Wan 4k+1). Parçalar birer kare örtüşür.
    Hızlı animasyonda biraz uzun çekim de tek parçada üretilir, sonra hafifçe yavaşlatılır."""
    limit, step = (WAN_MAX_FRAMES, 4) if model in WAN_FAMILY else (MAX_FRAMES, 8)
    needed = max(int(math.ceil(seconds * GEN_FPS)), 1)
    if model == "wan_hizli" and needed <= WAN_MAX_FRAMES * WAN_FAST_STRETCH:
        return [min(WAN_MAX_FRAMES, step * math.ceil(needed / step) + 1)]
    count = max(1, math.ceil(needed / (limit - 1)))
    per = math.ceil(needed / count)
    return [min(limit, step * math.ceil(per / step) + 1)] * count


def size_for(aspect: str, model: str = "ltx") -> tuple[int, int]:
    sizes = WAN_SIZES if model in WAN_FAMILY else SIZES
    return sizes.get(aspect, sizes["9:16"])


def build_workflow(prompt: str, image_name: str, width: int, height: int, frames: int, seed: int) -> dict:
    return {
        "ckpt": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": comfy.LTX_CHECKPOINT}},
        "te": {"class_type": "CLIPLoader", "inputs": {"clip_name": comfy.LTX_TEXT_ENCODER, "type": "ltxv", "device": "default"}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["te", 0]}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"text": NEGATIVE, "clip": ["te", 0]}},
        "img": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        # Model videolarla eğitildi; başlangıç karesine hafif sıkıştırma izi eklemek hareketi canlandırıyor.
        "pre": {"class_type": "LTXVPreprocess", "inputs": {"image": ["img", 0], "img_compression": 35}},
        "i2v": {
            "class_type": "LTXVImgToVideo",
            "inputs": {
                "positive": ["pos", 0], "negative": ["neg", 0], "vae": ["ckpt", 2], "image": ["pre", 0],
                "width": width, "height": height, "length": frames, "batch_size": 1, "strength": 1.0,
            },
        },
        "cond": {
            "class_type": "LTXVConditioning",
            "inputs": {"positive": ["i2v", 0], "negative": ["i2v", 1], "frame_rate": float(GEN_FPS)},
        },
        "sigmas": {"class_type": "ManualSigmas", "inputs": {"sigmas": SIGMAS}},
        "sampler": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "sample": {
            "class_type": "SamplerCustom",
            "inputs": {
                "model": ["ckpt", 0], "add_noise": True, "noise_seed": seed, "cfg": 1.0,
                "positive": ["cond", 0], "negative": ["cond", 1], "sampler": ["sampler", 0],
                "sigmas": ["sigmas", 0], "latent_image": ["i2v", 2],
            },
        },
        # Parça parça çözme: 6 GB'ta tüm kareleri tek seferde çözmek belleği aşıyor.
        "decode": {
            "class_type": "VAEDecodeTiled",
            "inputs": {
                "samples": ["sample", 0], "vae": ["ckpt", 2],
                "tile_size": 512, "overlap": 64, "temporal_size": 64, "temporal_overlap": 8,
            },
        },
        "video": {"class_type": "CreateVideo", "inputs": {"images": ["decode", 0], "fps": float(GEN_FPS)}},
        "save": {
            "class_type": "SaveVideo",
            "inputs": {
                "video": ["video", 0], "filename_prefix": "videostudio/klip", "format": "mp4", "format.codec": "h264",
                "format.codec.encoding": "re-encode", "format.codec.encoding.crf": 16.0,
            },
        },
    }


def build_wan_workflow(prompt: str, image_name: str, width: int, height: int, frames: int, seed: int,
                       fast: bool = False) -> dict:
    wf = _wan_nodes(prompt, image_name, width, height, frames, seed)
    if fast:
        wf["lora"] = {"class_type": "LoraLoaderModelOnly",
                      "inputs": {"model": ["unet", 0], "lora_name": comfy.WAN_FAST_LORA, "strength_model": 1.0}}
        wf["shift"]["inputs"]["model"] = ["lora", 0]
        wf["sample"]["inputs"].update(steps=WAN_FAST_STEPS, cfg=WAN_FAST_CFG, sampler_name=WAN_FAST_SAMPLER)
    return wf


def _wan_nodes(prompt: str, image_name: str, width: int, height: int, frames: int, seed: int) -> dict:
    return {
        "unet": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": comfy.WAN_MODEL}},
        "shift": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["unet", 0], "shift": WAN_SHIFT}},
        "te": {"class_type": "CLIPLoader", "inputs": {"clip_name": comfy.WAN_TEXT_ENCODER, "type": "wan", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": comfy.WAN_VAE}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["te", 0]}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"text": WAN_NEGATIVE, "clip": ["te", 0]}},
        "img": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "i2v": {
            "class_type": "Wan22ImageToVideoLatent",
            "inputs": {"vae": ["vae", 0], "width": width, "height": height, "length": frames, "batch_size": 1,
                       "start_image": ["img", 0]},
        },
        "sample": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["shift", 0], "seed": seed, "steps": WAN_STEPS, "cfg": WAN_CFG, "sampler_name": "uni_pc",
                "scheduler": "simple", "positive": ["pos", 0], "negative": ["neg", 0], "latent_image": ["i2v", 0],
                "denoise": 1.0,
            },
        },
        "decode": {
            "class_type": "VAEDecodeTiled",
            "inputs": {
                "samples": ["sample", 0], "vae": ["vae", 0],
                "tile_size": 512, "overlap": 64, "temporal_size": 64, "temporal_overlap": 8,
            },
        },
        "video": {"class_type": "CreateVideo", "inputs": {"images": ["decode", 0], "fps": float(GEN_FPS)}},
        "save": {
            "class_type": "SaveVideo",
            "inputs": {
                "video": ["video", 0], "filename_prefix": "videostudio/klip", "format": "mp4", "format.codec": "h264",
                "format.codec.encoding": "re-encode", "format.codec.encoding.crf": 16.0,
            },
        },
    }


def _base() -> str:
    with Session(engine) as session:
        return read_all(session)["comfyui_url"].rstrip("/")


def _drop_output(info: dict) -> None:
    """ComfyUI'ın çıktı klasöründe kopya birikmesin (yalnızca uygulamanın kendi ComfyUI'ı için)."""
    path = comfy_process.PORTABLE / "ComfyUI" / "output" / info.get("subfolder", "") / info.get("filename", "")
    if path.is_file():
        path.unlink(missing_ok=True)


def render_segment(image: Path, prompt: str, width: int, height: int, frames: int, seed: int,
                   should_stop: Callable[[], bool], model: str = "ltx") -> bytes:
    base = _base()
    if model in WAN_FAMILY:
        fast = model == "wan_hizli"
        family, timeout = "wan", WAN_TIMEOUT

        def build(*args):
            return build_wan_workflow(*args, fast=fast)
    else:
        build, family, timeout = build_workflow, "ltxv", TIMEOUT
    with gpu.use("comfy"):
        comfy_process.ensure_running(base)
        name = comfy.upload_image(base, image)
        data, info = comfy.run(base, build(prompt, name, width, height, frames, seed), family, timeout, should_stop)
    _drop_output(info)
    return data


def has_fake_text(video: Path) -> bool:
    """Modelin uydurduğu altyazı var mı (işlemcide, ses motorunun ortamında). Denetim yapılamazsa False."""
    if not (voice.installed() and TEXT_RUNNER.exists() and voice.model_status().get("text")):
        return False
    found: dict = {}
    try:
        voice.run_batch("textcheck", {"items": [{"id": 1, "video": str(video)}]}, found.update,
                        runner=TEXT_RUNNER, label="Yazı denetimi")
    except voice.VoiceError as exc:
        log.warning("Klipte yazı denetimi yapılamadı: %s", exc)
        return False
    return bool(found.get("text"))


def make_clip(image: Path, prompt: str, seed: int, seconds: float, aspect: str, out: Path,
              out_size: tuple[int, int], work: Path, should_stop: Callable[[], bool] = lambda: False) -> None:
    """Sahne klibini ayarlardaki modelle üretir. Biten parçalar diskte kalır; iş kesilirse kalan parçadan devam edilir."""
    model = current_model()
    width, height = size_for(aspect, model)
    plan = frames_for(seconds, model)
    segments: list[Path] = []
    start = image
    for i, frames in enumerate(plan):
        seg = work / f"{out.stem}_{model}{i}_{seed}_{frames}f_{width}x{height}.mp4"
        if not seg.is_file():
            tmp = seg.with_suffix(".tmp.mp4")
            for attempt in range(TEXT_RETRIES + 1):
                tmp.write_bytes(render_segment(start, prompt, width, height, frames, seed + i + 1000 * attempt, should_stop, model))
                if attempt == TEXT_RETRIES or not has_fake_text(tmp):
                    break
                log.info("%s parça %d: video modeli kareye yazı çizdi, başka tohumla yeniden üretiliyor", out.stem, i)
            tmp.replace(seg)
        segments.append(seg)
        if i < len(plan) - 1:
            start = work / f"{seg.stem}_son.png"
            media.last_frame(seg, start)
    produced = (sum(plan) - (len(plan) - 1)) / GEN_FPS
    stretch = min(seconds / produced, WAN_FAST_STRETCH) if model == "wan_hizli" and seconds > produced else 1.0
    media.fit_clip(segments, out, seconds, *out_size, stretch=stretch)


def fallback_prompt(scene: Scene, speaking: bool) -> str:
    action = (
        "The character stays in place facing the camera, the whole face visible, "
        "with small natural head movements and a relaxed mouth. " if speaking else ""
    )
    return (
        f"{action}Gentle, slow motion in the scene, subtle movement of hair, clothes and background elements. "
        f"{scene.image_prompt}. The camera is static. Consistent lighting, high quality."
    )


def scene_images(scenes: list[Scene]) -> dict[int, bytes]:
    """Sahne id -> küçültülmüş JPEG (sahne sırasıyla). Görseli okunamayan sahne atlanır."""
    out: dict[int, bytes] = {}
    for s in scenes:
        src = UPLOAD_DIR / s.image_path if s.image_path else None
        if not src or not src.is_file():
            continue
        tmp = DATA_DIR / "tmp" / f"gemini_{s.id}.jpg"
        tmp.parent.mkdir(exist_ok=True)
        try:
            media.shrink_image(src, tmp, IMAGE_SIDE)
            out[s.id] = tmp.read_bytes()
        except (media.MediaError, OSError) as exc:
            log.warning("Sahne %s görseli Gemini'ye eklenemedi: %s", s.order, exc)
        finally:
            tmp.unlink(missing_ok=True)
    return out


def write_prompts(video_id: int) -> None:
    """Video sahnelerinin LTX istemlerini tek Gemini çağrısıyla yazar; Gemini yoksa yerel istem kullanılır."""
    with Session(engine) as session:
        video = session.get(Video, video_id)
        wf = session.get(Workflow, video.workflow_id)
        scenes = [s for s in session.exec(select(Scene).where(Scene.video_id == video_id).order_by(Scene.order))
                  if s.kind == "video" and not s.video_prompt]
        if not scenes:
            return
        settings = read_all(session)
        chars = workflow_characters(session, wf.id)
        names = {c.id: c.name for c in chars}
        images = scene_images(scenes)
        payload = {
            "style": imaging.style_text(wf.style, wf.custom_style),
            "characters": [{"name": c.name, "tag": c.prompt_en} for c in chars if c.prompt_en],
            "scenes": [
                {
                    "n": s.order,
                    "image": list(images).index(s.id) + 1 if s.id in images else None,
                    "image_prompt": s.image_prompt,
                    "setting_tr": s.setting,
                    "description_tr": s.description,
                    "emotion_tr": s.emotion,
                    "camera_tr": s.camera,
                    "motion": s.motion,
                    "speaking_character": names.get(s.speaker_character_id, "") if s.line.strip() else "",
                }
                for s in scenes
            ],
        }
        key, models = gemini.credentials(settings)
        model = settings["video_model"] if settings["video_model"] in MODELS else "wan_hizli"
        ids = [s.id for s in scenes]
    schema = {
        "type": "object",
        "properties": {
            "scenes": {
                "type": "array",
                "minItems": len(ids),
                "maxItems": len(ids),
                "items": {"type": "object", "properties": {"prompt": {"type": "string"}}, "required": ["prompt"]},
            }
        },
        "required": ["scenes"],
    }
    try:
        data, _ = gemini.generate_json(key, models, prompt_system(model), json.dumps(payload, ensure_ascii=False), schema,
                                       images=list(images.values()))
        prompts = [str(item.get("prompt", "")).strip() for item in data.get("scenes", [])]
    except gemini.GeminiError as exc:
        log.warning("Video istemleri Gemini ile yazılamadı, yerel istem kullanılacak: %s", exc)
        prompts = []
    with Session(engine) as session:
        for n, scene_id in enumerate(ids):
            s = session.get(Scene, scene_id)
            speaking = bool(s.line.strip() and s.speaker_character_id)
            s.video_prompt = (prompts[n] if n < len(prompts) else "") or fallback_prompt(s, speaking)
            session.add(s)
        session.commit()
