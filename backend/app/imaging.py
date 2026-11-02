"""Görsel üretimi (Faz 3): tariften karakter adayları ve storyboard sahne görselleri.

Sıra: önce karakter adayları (kullanıcı başında bekliyor), sonra sahne istemleri
(Gemini, ağ), sonra sahne görselleri (ComfyUI, ekran kartı) tek tek. Ekran kartında
aynı anda tek iş çalışır; iş kalmayınca modeller VRAM'den boşaltılır.
"""

import asyncio
import json
import logging
import random
import re
import shutil
from pathlib import Path

from sqlmodel import Session, select

from app import comfy, comfy_process, gemini, gpu, image_check, options, power
from app.db import UPLOAD_DIR, engine
from app.files import delete_file, save_bytes
from app.models import Character, CharacterCandidate, CharacterImage, Scene, Video, Workflow, now
from app.routers.settings import read_all
from app.validation import workflow_characters

log = logging.getLogger("videostudio.imaging")

POLL_SECONDS = 1.0

# Kısa tutulur: CLIP'in ilk 77 tokenı en güçlüdür, mekân ve karakter oraya sığmalı.
STYLE_PREFIX = {
    "gercekci": "cinematic film still, photorealistic, natural lighting",
    "3d": "3d animated movie still, pixar style, vibrant colors",
    "anime": "anime key visual, cel shading, vibrant colors",
}
QUALITY_SUFFIX = "highly detailed"
# DG Slow English karşılaştırması (28 Ekim): bizde sahne tek tona kayıyordu (balkabağı tarlasında her şey turuncu)
# ve mekânlar boştu. FLUX istemine eklenir.
PALETTE = (
    "Bright, colorful, saturated palette: mix pinks, blues, purples, greens and yellows across the scene, "
    "never one dominant color tone; keep the setting's time of day."
)
# Video 9 (29 Ekim): "keep the setting's time of day" akşam sahnelerini neredeyse siyah çizdirdi.
BRIGHT_LIGHTING = (
    "Bright, clear animated-movie lighting with soft shadows, even indoors, in the evening or at night "
    "(lamps on, glowing windows, moonlit blue sky); faces always well lit, never a dark or murky frame."
)
LIVELY_BACKGROUND = (
    "Lively background full of small details; where the place would naturally have them, small distant background "
    "people or animals go about their day, generic strangers who look nothing like the main characters. "
    "Background people stay small and far away, never in the foreground and never larger than the main characters."
)
# Video 13-14 (2 Kasım): "where the place would naturally have them" FLUX'ta işlemedi; yatak odası ve banyoda
# bile yabancılar çizildi. Ev içi mekânlarda arka plan insansız istenir.
EMPTY_BACKGROUND = (
    "Lively background full of small props and details, but no other people at all: only the named characters "
    "are in this private room, no strangers, no extra children or adults in the background."
)
PRIVATE_PLACES = (
    "bedroom", "bathroom", "kitchen", "living room", "hallway", "dining room", "nursery", "attic", "basement",
    "garage", "home", "house", "porch", "inside", "indoors", "car", "tent", "closet",
    "yatak odası", "banyo", "mutfak", "salon", "oturma odası", "koridor", "ev", "araba", "çadır",
)


def background_line(setting: str) -> str:
    """Ev içi/özel mekânda kalabalık yok; okul, sokak, market gibi diğer yerlerde arka plan hayatı var."""
    first = setting.lower().split(",")[0]  # mekânın adı ilk parçada: "Rose's cozy kitchen, sunny morning, ..."

    def has(words: tuple[str, ...]) -> bool:
        return any(re.search(r"\b" + re.escape(w) + r"\b", first) for w in words)

    # "old house at the end of the street": sokak geçse de mekân ev.
    if has(PRIVATE_PLACES):
        return EMPTY_BACKGROUND
    return LIVELY_BACKGROUND
NEGATIVE = (
    "lowres, blurry, jpeg artifacts, deformed, disfigured, bad anatomy, extra limbs, extra fingers, "
    "mutated hands, text, watermark, logo, signature, frame, nsfw"
)
# Yalnızca kaliteli modda etkili: Lightning CFG 1.0 ile çalışır ve negatif promptu kullanmaz.
SCENE_NEGATIVE = (
    f"{NEGATIVE}, plain background, studio background, grey background, simple background, character sheet, "
    "duplicate, clone, two heads, stacked, multiple views"
)
# (üretim genişliği, yüksekliği, çıktı genişliği, yüksekliği). 768x1344 gibi çok uzun karede IP-Adapter
# karakteri üst üste kopyalıyor; SDXL'in 832x1216 kovasında üretip ortadan 9:16'ya kırpılır.
SIZES = {
    "9:16": (832, 1216, 720, 1280),
    "16:9": (1216, 832, 1280, 720),
    "4:5": (896, 1152, 896, 1152),
    "1:1": (1024, 1024, 1024, 1024),
}
# FLUX Kontext ~1 MP'de en iyi; çıktı ortadan kırpılır. Yakın plan bu görselden kırpıldığı için çıktı büyük tutulur.
FLUX_SIZES = {
    "9:16": (768, 1344, 756, 1344),
    "16:9": (1344, 768, 1344, 756),
    "4:5": (896, 1120, 896, 1120),
    "1:1": (1024, 1024, 1024, 1024),
}
CANDIDATE_SIZE = (896, 1152)
IMAGE_MODELS = {"flux": "FLUX.1 Kontext (karakter tutarlı, kaliteli)", "sdxl": "SDXL + IP-Adapter (hızlı)"}
ACTIVE_VIDEO_STATUSES = ("gorsel_uretiliyor", "storyboard_onayi")
PROMPT_BATCH = 15  # görsel istemleri bu kadar sahnelik gruplarla yazılır (Flash-Lite 16 elemandan uzun diziyi reddediyor)

PROMPT_SYSTEM = """You write image prompts for SDXL (Stable Diffusion XL). Output English only.
- characters[].tag: compact appearance tag translated from the Turkish description: age, gender or species, hair, clothing, colors, distinctive features. 8-20 words. No names, no art-style words.
- scenes[].setting: where and when, 10-22 words, comma-separated: place, time of day, bright lighting (even at night: lamps on, glowing windows), weather, 2-3 colorful props or details of the place (e.g. balloons, flower beds, striped awnings, painted signs) and, in public places, background people. Use the exact same wording for the same location across scenes so backgrounds stay consistent.
- scenes[].action: 8-25 words, comma-separated: shot framing (from the camera note), what the subject does, facial expression, mood. Refer to characters only with a short noun ("the girl", "the owl"); never describe their appearance (added automatically).
- If the camera note has an angle after "·" (önden, yandan, arkadan, omuz üstünden, gözünden, alttan, üstten), the camera angle sentence is added automatically: write only the framing size, never a different angle, and keep the action consistent with it (e.g. in "omuz üstünden" the speaker faces the camera; in "gözünden" the viewer is not in characters, only their hands may be mentioned).
- Use the given frame. For vertical frames prefer medium or wide shots; never extreme close-ups (the model duplicates the character).
- No art-style words (added automatically). Nothing written or printed in the image.
- scenes[].characters: names of the characters visible in the frame, from the given list, ordered left to right as they stand in the frame; the action must describe them in the same left-to-right order. Every character the description names or the action refers to must be in this list. May be empty for landscape shots."""


def new_seed() -> int:
    return random.randint(1, 2**31 - 1)


def style_text(style: str | None, custom: str = "") -> str:
    if style == "ozel":
        return custom.strip() or "high quality illustration"
    return STYLE_PREFIX.get(style or "", STYLE_PREFIX["3d"])


def compose(style: str, scene_prompt: str, tags: list[str], setting: str = "") -> str:
    # Mekân ve karakter aksiyondan önce gelir; sonda kalan kısım zayıf etkiler.
    parts = [style, setting, *tags, scene_prompt, QUALITY_SUFFIX]
    return ", ".join(p.strip().rstrip(",") for p in parts if p and p.strip())


def current_image_model() -> str:
    """Ayardaki görsel modeli; FLUX kurulu değilse SDXL."""
    with Session(engine) as session:
        model = read_all(session)["image_model"]
    if model == "flux" and not comfy_process.model_status()["flux"]:
        return "sdxl"
    return model if model in IMAGE_MODELS else "sdxl"


def angle_of(camera: str) -> str:
    """Sahnenin camera metnindeki açı anahtarı ("yakın plan · omuz üstünden" -> "over_shoulder")."""
    labels = {tr: key for key, tr in options.ANGLES.items()}
    return next((labels[p.strip()] for p in camera.split("·") if p.strip() in labels), "")


def pov_cast(names: list[str], angle: str, speaker: str) -> list[str]:
    """Gözünden çekimde bakan kişi çizilmez (yalnız elleri görünür); kamera konuşana ya da ilk karaktere bakar."""
    if angle != "pov" or len(names) < 2:
        return names
    return [speaker if speaker in names else names[0]]


def camera_sentence(angle: str, ids: list[int], speaker_id: int | None) -> str:
    """İstemin başına giden kamera cümlesi. Karakterler referans görsel numarasıyla anılır."""
    ref = {cid: f"the character from reference image {i + 1}" for i, cid in enumerate(ids)}
    face = ref.get(facing_id(ids, speaker_id), "the character")
    back = next((ref[c] for c in ids if ref[c] != face), "")
    if angle == "over_shoulder" and back:
        return (f"Over-the-shoulder shot: {back} is in the foreground seen from behind, only the back of the head "
                f"and one shoulder, large and softly out of focus at the frame edge; {face} faces the camera behind them.")
    sentences = {
        "over_shoulder": f"Over-the-shoulder shot: a blurred shoulder in the foreground, {face} faces the camera.",
        "pov": f"First-person point of view shot: the camera is the eyes of someone standing in front of {face}; "
               f"only that person's hands reach in from the bottom edge of the frame, no face. {face} looks straight into the camera.",
        "back": "Shot from behind: the characters are seen from behind, facing away from the camera toward the scene ahead.",
        "side": "Side view: the characters are seen in profile from the side, not looking at the camera.",
        "front": "Front view: the characters face the camera.",
        "low": "Low-angle shot from near the ground, looking up at the characters.",
        "high": "High-angle shot looking down at the characters from above.",
    }
    return sentences.get(angle, "")


def flux_prompt(style: str, action: str, setting: str, tags: list[str], camera: str = "") -> str:
    """FLUX Kontext doğal dil ister. Karakterler referans görsellerle aynı sırada (soldan sağa) anılır.
    Kamera açısı en başta: sonda kalınca model karakteri referanstaki gibi önden çiziyordu."""
    parts = [f"{style}, cinematic composition, rich detailed background.", PALETTE, BRIGHT_LIGHTING,
             background_line(setting)]
    if camera:
        parts.append(camera)
    if setting:
        parts.append(f"Setting: {setting}.")
    if tags:
        order = " from left to right" if len(tags) > 1 and not camera else ""
        who = "; ".join(f"{tag} (reference image {i + 1})" for i, tag in enumerate(tags))
        parts.append(
            f"Characters{order}: {who}. Keep each character's face, hair, clothes and colors exactly as in their "
            "reference image, but place them naturally in this new scene, not on the reference background."
        )
        if len(tags) > 1:
            # İki karakterde saç modeli ve aksesuar diğerine geçiyordu (oğlanda kızın tokaları).
            parts.append("Each character keeps only their own hairstyle, hair accessories and outfit; never copy them to another character.")
        # Referanstaki karakter bazen iki kez çiziliyordu (yan yana iki aynı köpek).
        # "main": arka plandaki kalabalık bu sayıya girmez.
        count = f"exactly {len(tags)} main character" + ("s" if len(tags) > 1 else "")
        parts.append(f"The image shows {count}, each appearing only once; no duplicates, twins or extra copies of any character.")
    parts.append(f"Action: {action}.")
    parts.append("No text, no captions, no watermark.")
    return " ".join(parts)


# YouTube kapağı (29 Ekim, rakip kapak incelemesi): sahne görselleri kapak için fazla sakin ve uzaktı. Kapak ayrı
# çizilir: yüze çok yakın, abartılı ifade, çizgi film efektleri, doygun renk; sol üçte bir konuşma balonuna boş kalır.
# 2 Kasım (DG / Daily English World karşılaştırması): yüze çok yakın kapakta yer ve olay anlaşılmıyordu.
# Rakiplerin tuttuğu kapak bütün durumu bir bakışta gösterir: mekân + karakterler + büyük bir nesne.
THUMBNAIL_STYLE = (
    "YouTube thumbnail for a cartoon series, medium-wide shot that tells the whole situation at a glance: the place "
    "is clearly visible, the characters are shown from head to knees in the right two thirds of the frame with very "
    "exaggerated cartoon facial expressions and big gestures, one big story object is large and in sharp focus, "
    "comic effect marks (sweat drops, motion lines, small stars), very saturated vivid colors, bright high-contrast "
    "lighting with a rim light. The bottom-left corner of the frame is calm and uncluttered."
)


def thumbnail_prompt(style: str, description: str, tags: list[str]) -> str:
    """Kapak görseli istemi; karakterler referans görsel sırasıyla (ilk karakter balonu söyler)."""
    parts = [f"{style}.", THUMBNAIL_STYLE]
    if tags:
        who = "; ".join(f"{tag} (reference image {i + 1})" for i, tag in enumerate(tags))
        parts.append(f"Characters: {who}. Keep each character's face, hair, clothes and colors exactly as in their "
                     "reference image.")
        count = f"exactly {len(tags)} main character" + ("s" if len(tags) > 1 else "")
        parts.append(f"The image shows {count}, each appearing only once.")
    parts.append(f"Moment: {description}.")
    parts.append("No text, no letters, no captions, no watermark.")
    return " ".join(parts)


def thumbnail_job(session: Session, character_ids: list[int], prompt: str, seed: int) -> comfy.ImageJob:
    width, height, out_width, out_height = FLUX_SIZES["16:9"]
    refs = [ref for ref in (_reference(session, cid) for cid in character_ids) if ref]
    return comfy.ImageJob(prompt, "", width, height, seed, model="flux", references=refs,
                          out_width=out_width, out_height=out_height)


def scene_prompt(
    style: str, action: str, setting: str, tags: list[tuple[int, str]], model: str = "sdxl", camera: str = ""
) -> tuple[str, str]:
    """(image_prompt, image_regions). Tek karakterde etiket istemde; birden çok karakterde her etiket
    kendi şeridine gider, ortak istem yalnızca sayıyı ve aksiyonu söyler."""
    if model == "flux":
        # Bölge (şerit) yok; listede yalnızca soldan sağa karakterler durur (referans sırası, yakın plan odağı).
        regions = json.dumps([{"character_id": cid} for cid, _ in tags]) if tags else ""
        return flux_prompt(style, action, setting, [t for _, t in tags], camera), regions
    action = f"{camera} {action}".strip()
    if len(tags) < 2:
        return compose(style, action, [t for _, t in tags], setting), ""
    regions = [{"character_id": cid, "prompt": compose(style, "full body", [tag])} for cid, tag in tags]
    return compose(style, f"{len(tags)} characters side by side, {action}", [], setting), json.dumps(regions, ensure_ascii=False)


def visible_names(picked: list[str], description: str, names: list[str]) -> list[str]:
    """Gemini'nin seçtiği karakterler, sonuna açıklamada adı geçip unutulanlar eklenir. Yoksa aksiyon
    "the man" der, model referanssız rastgele biri çizer; senaryo da o karakteri görselde sanır."""
    named = [n for n in names if re.search(rf"\b{re.escape(n)}\b", description)]
    return list(dict.fromkeys([*picked, *named]))


def _gemini(session: Session) -> tuple[str, list]:
    return gemini.credentials(read_all(session))


def character_tags(session: Session, characters: list[Character], fresh: dict[str, str]) -> dict[int, str]:
    """Saklı etiketi kullanır; tarif değiştiyse Gemini'nin yeni yazdığını kaydeder."""
    tags = {}
    for c in characters:
        if c.prompt_en and c.prompt_src == c.description:
            tags[c.id] = c.prompt_en
        elif fresh.get(c.name):
            c.prompt_en, c.prompt_src = fresh[c.name].strip(), c.description
            session.add(c)
            tags[c.id] = c.prompt_en
    return tags


def own_image(scene: Scene) -> bool:
    """Görseli kendisi üretilen sahne (çekim çekim modunda bazı çekimler başka sahnenin görselini kullanır)."""
    return not scene.image_from


def build_scene_prompts(video_id: int) -> None:
    """Kendi görseli olan sahnelerin İngilizce görsel istemlerini yazar (uzun videoda gruplar halinde);
    görseli paylaşan sahneler kaynağın istemini alır."""
    with Session(engine) as session:
        ids = [
            s.id
            for s in session.exec(select(Scene).where(Scene.video_id == video_id).order_by(Scene.order))
            if own_image(s) and not s.image_prompt
        ]
    for i in range(0, len(ids), PROMPT_BATCH):
        _build_prompts(video_id, ids[i : i + PROMPT_BATCH])
    with Session(engine) as session:
        scenes = session.exec(select(Scene).where(Scene.video_id == video_id)).all()
        by_order = {s.order: s for s in scenes}
        for s in scenes:
            src = by_order.get(s.image_from)
            if src and not s.image_prompt:
                s.image_prompt, s.image_regions, s.ref_character_id = src.image_prompt, src.image_regions, src.ref_character_id
                s.image_prompt = s.image_prompt or src.description
                session.add(s)
        session.commit()


def _build_prompts(video_id: int, scene_ids: list[int]) -> None:
    with Session(engine) as session:
        video = session.get(Video, video_id)
        wf = session.get(Workflow, video.workflow_id)
        chars = workflow_characters(session, wf.id)
        scenes = [session.get(Scene, i) for i in scene_ids]
        names = {c.id: c.name for c in chars}
        key, models = _gemini(session)
        aspect = options.PLATFORMS.get(wf.platform or "", {}).get("aspect", "9:16")
        _, _, width, height = SIZES.get(aspect, SIZES["9:16"])
        payload = {
            "frame": f"{'vertical' if height > width else 'horizontal' if width > height else 'square'} {aspect}",
            "characters": [{"name": c.name, "description": c.description} for c in chars],
            "scenes": [
                {
                    "n": s.order,
                    "setting": s.setting,
                    "description": s.description,
                    "emotion": s.emotion,
                    "camera": s.camera,
                    "speaker": names.get(s.speaker_character_id, ""),
                }
                for s in scenes
            ],
        }
    char_names = [c.name for c in chars] or ["-"]
    schema = {
        "type": "object",
        "properties": {
            "characters": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"name": {"type": "string", "enum": char_names}, "tag": {"type": "string"}},
                    "required": ["name", "tag"],
                },
            },
            "scenes": {
                "type": "array",
                "minItems": len(payload["scenes"]),
                "maxItems": len(payload["scenes"]),
                "items": {
                    "type": "object",
                    "properties": {
                        "setting": {"type": "string"},
                        "action": {"type": "string"},
                        "characters": {"type": "array", "items": {"type": "string", "enum": char_names}},
                    },
                    "required": ["setting", "action", "characters"],
                },
            },
        },
        "required": ["characters", "scenes"],
    }
    data, _ = gemini.generate_json(key, models, PROMPT_SYSTEM, json.dumps(payload, ensure_ascii=False), schema)

    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "gorsel_uretiliyor":
            return
        wf = session.get(Workflow, video.workflow_id)
        chars = workflow_characters(session, wf.id)
        by_name = {c.name: c for c in chars}
        fresh = {c.get("name", ""): c.get("tag", "") for c in data.get("characters", [])}
        tags = character_tags(session, chars, fresh)
        has_ref = {c.id for c in chars if session.exec(select(CharacterImage).where(CharacterImage.character_id == c.id)).first()}
        style = style_text(wf.style, wf.custom_style)
        scenes = [session.get(Scene, i) for i in scene_ids]
        model = current_image_model()
        for scene, item in zip(scenes, data.get("scenes", [])):
            angle = angle_of(scene.camera)
            picked = visible_names(item.get("characters", []), scene.description, list(by_name))
            picked = pov_cast(picked, angle, names.get(scene.speaker_character_id, ""))
            present = [by_name[n] for n in picked if n in by_name]
            cast = [(c.id, tags[c.id]) for c in present if c.id in tags]
            camera = camera_sentence(angle, [cid for cid, _ in cast], scene.speaker_character_id)
            scene.image_prompt, scene.image_regions = scene_prompt(
                style, item.get("action", ""), item.get("setting", ""), cast, model, camera
            )
            scene.ref_character_id = next((c.id for c in present if c.id in has_ref), None)
            session.add(scene)
        for scene in scenes[len(data.get("scenes", [])) :]:
            scene.image_prompt, scene.image_regions = compose(style, scene.description, []), ""
            session.add(scene)
        session.commit()


def character_tag_for(character_id: int) -> str:
    with Session(engine) as session:
        c = session.get(Character, character_id)
        if c.prompt_en and c.prompt_src == c.description:
            return c.prompt_en
        key, models = _gemini(session)
        description = c.description
    schema = {"type": "object", "properties": {"tag": {"type": "string"}}, "required": ["tag"]}
    data, _ = gemini.generate_json(
        key,
        models,
        PROMPT_SYSTEM,
        json.dumps({"characters": [{"name": "X", "description": description}], "scenes": []}, ensure_ascii=False)
        + "\nReturn only the tag of this one character.",
        schema,
    )
    with Session(engine) as session:
        c = session.get(Character, character_id)
        c.prompt_en, c.prompt_src = data["tag"].strip(), description
        session.add(c)
        session.commit()
        return c.prompt_en


def _settings() -> tuple[str, bool, float]:
    with Session(engine) as session:
        s = read_all(session)
    try:
        weight = float(s["ipadapter_weight"])
    except ValueError:
        weight = 0.5
    return s["comfyui_url"].rstrip("/"), s["image_quality"] != "kaliteli", weight


def _reference(session: Session, character_id: int | None, view: str = "front"):
    """Karakterin istenen açıdaki referansı; o açı yoksa ön fotoğraf, o da yoksa ilk fotoğraf."""
    if not character_id:
        return None
    rows = session.exec(
        select(CharacterImage).where(CharacterImage.character_id == character_id).order_by(CharacterImage.id)
    ).all()
    img = next((r for r in rows if r.view == view), None) or next((r for r in rows if r.view == "front"), None)
    img = img or (rows[0] if rows else None)
    path = UPLOAD_DIR / img.path if img else None
    return path if path and path.is_file() else None


def facing_id(ids: list[int], speaker_id: int | None) -> int | None:
    """Kameraya yüzü dönük karakter: konuşan karedeyse o, değilse ilk karakter."""
    return speaker_id if speaker_id in ids else (ids[0] if ids else None)


def ref_view(angle: str, faces_camera: bool) -> str:
    """Sahne açısına göre karakterin hangi açı fotoğrafı referans olur."""
    if angle in ("side", "back"):
        return angle
    if angle == "over_shoulder" and not faces_camera:
        return "back"  # önde sırtı dönük duran karakter
    return "front"


LORA_PREFIX = "videostudio_karakter_"


def character_lora(session: Session, character_id: int | None) -> tuple[str, str] | None:
    """Hazır karakter LoRA'sını ComfyUI'ın loras klasörüne koyar; (ComfyUI adı, tetik sözcüğü)."""
    c = session.get(Character, character_id) if character_id else None
    if not c or c.lora_status != "hazir" or not c.lora_path:
        return None
    src = UPLOAD_DIR / c.lora_path
    if not src.is_file():
        return None
    folder = comfy_process.MODELS / "loras"
    # Ad dosyaya göre değişir; yeniden eğitilen LoRA ComfyUI önbelleğindeki eskisiyle karışmaz.
    dest = folder / f"{LORA_PREFIX}{c.id}_{src.stem}.safetensors"
    if not dest.is_file() or dest.stat().st_size != src.stat().st_size:
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob(f"{LORA_PREFIX}{c.id}_*.safetensors"):
            old.unlink(missing_ok=True)
        shutil.copyfile(src, dest)
    return dest.name, c.lora_trigger


def with_trigger(prompt: str, trigger: str) -> str:
    if not trigger or trigger in prompt:
        return prompt
    return f"{trigger}, {prompt}"


_ipadapter_ok = False


def _use_ipadapter(base: str) -> bool:
    # Yalnızca olumlu sonuç saklanır; modeller sonradan inerse yeniden denenir.
    global _ipadapter_ok
    if not _ipadapter_ok:
        _ipadapter_ok = comfy_process.model_status()["ipadapter"] and comfy.has_node(base, "IPAdapterAdvanced")
        if not _ipadapter_ok:
            log.warning("IP-Adapter yok; sahneler yalnızca tarifle üretilecek")
    return _ipadapter_ok


def render(job: comfy.ImageJob) -> bytes:
    base = job_base()
    with gpu.use("comfy"):
        comfy_process.ensure_running(base)
        return comfy.generate(base, job, use_ipadapter=_use_ipadapter(base))


def job_base() -> str:
    return _settings()[0]


def _release_comfy() -> None:
    # Boştaki ComfyUI ~4 GB RAM tutuyor; 16 GB laptopta ses motoru o zaman yüklenemiyor (Windows 1455).
    comfy.free_memory(job_base())
    comfy_process.stop()


gpu.on_release("comfy", _release_comfy)


VIEW_TEXT = {
    "side": "seen from the side in full profile, facing left, the whole body turned sideways",
    "back": "seen from directly behind, back view, facing away from the camera, the face not visible",
}


def view_prompt(style: str, view: str) -> str:
    """Ön referanstan aynı karakterin yan/arka görünümü (FLUX Kontext)."""
    return (
        f"{style_text(style)}. The same character as in the reference image, full body, {VIEW_TEXT[view]}, "
        "standing, neutral pose, plain light grey studio background, centered. Keep the hair, body, clothes and colors "
        "exactly as in the reference image. Exactly one character, no text."
    )


def candidate_job(session: Session, character_id: int, style: str, seed: int, view: str, fast: bool) -> comfy.ImageJob:
    if view in VIEW_TEXT:
        front = _reference(session, character_id)
        if not front:
            raise comfy.ComfyError("Yan/arka görünüm için önce karakterin ön fotoğrafı olmalı")
        if current_image_model() != "flux":
            raise comfy.ComfyError("Yan/arka görünüm FLUX Kontext ister; API / Motor Ayarları'ndan FLUX'u seç")
        width, height, out_width, out_height = FLUX_SIZES["4:5"]
        return comfy.ImageJob(view_prompt(style, view), "", width, height, seed, model="flux", references=[front],
                              out_width=out_width, out_height=out_height)
    width, height = CANDIDATE_SIZE
    prompt = (
        f"{style_text(style)}, full body character design of {character_tag_for(character_id)}, standing, neutral pose, "
        "looking at the camera, plain light grey studio background, centered"
    )
    return comfy.ImageJob(prompt, NEGATIVE, width, height, seed, fast)


def generate_candidate(candidate_id: int) -> None:
    with Session(engine) as session:
        cand = session.get(CharacterCandidate, candidate_id)
        cand.status = "uretiliyor"
        session.add(cand)
        session.commit()
        character_id, style, seed, view = cand.character_id, cand.style, cand.seed, cand.view
    base, fast, _ = _settings()
    try:
        with Session(engine) as session:
            job = candidate_job(session, character_id, style, seed, view, fast)
        data = render(job)
        error = ""
    except (comfy.ComfyError, gemini.GeminiError) as exc:
        data, error = None, str(exc)
    with Session(engine) as session:
        cand = session.get(CharacterCandidate, candidate_id)
        if not cand:
            return
        if data:
            cand.path = save_bytes(data, f"characters/{character_id}/candidates", f"aday_{seed}")
            cand.status = "hazir"
        else:
            cand.status, cand.error = "hata", error
        session.add(cand)
        session.commit()


def scene_references(session: Session, scene: Scene) -> list[tuple[str, Path]]:
    """Denetime giden (karakter adı, referans görseli), çizime giden sırayla."""
    regions = json.loads(scene.image_regions) if scene.image_regions else []
    ids = [r.get("character_id") for r in regions] or [scene.ref_character_id]
    out = []
    for cid in ids:
        path, character = _reference(session, cid), session.get(Character, cid) if cid else None
        if path and character:
            out.append((character.name, path))
    return out


def flux_job(session: Session, scene: Scene, prompt: str, aspect: str) -> comfy.ImageJob:
    width, height, out_width, out_height = FLUX_SIZES.get(aspect, FLUX_SIZES["9:16"])
    regions = json.loads(scene.image_regions) if scene.image_regions else []
    ids = [r.get("character_id") for r in regions] or [scene.ref_character_id]
    # Yandan/arkadan çekimde karakterin yan/arka fotoğrafı: önden referansla model karakteri hep önden çiziyordu.
    angle, facing = angle_of(scene.camera), facing_id(ids, scene.speaker_character_id)
    refs = [ref for ref in (_reference(session, cid, ref_view(angle, cid == facing)) for cid in ids) if ref]
    return comfy.ImageJob(
        prompt, "", width, height, scene.image_seed, model="flux", references=refs,
        out_width=out_width, out_height=out_height,
    )


def generate_scene(scene_id: int) -> None:
    with Session(engine) as session:
        scene = session.get(Scene, scene_id)
        video = session.get(Video, scene.video_id)
        wf = session.get(Workflow, video.workflow_id)
        aspect = options.PLATFORMS.get(wf.platform or "", {}).get("aspect", "9:16")
        width, height, out_width, out_height = SIZES.get(aspect, SIZES["9:16"])
        scene.image_status, scene.image_error = "uretiliyor", ""
        if not scene.image_seed:
            scene.image_seed = new_seed()
        session.add(scene)
        session.commit()
        _, fast, weight = _settings()
        prompt = scene.image_prompt or compose(style_text(wf.style, wf.custom_style), scene.description, [])
        flux = current_image_model() == "flux"
        regions = [] if flux else [
            comfy.Region(r["prompt"], _reference(session, r.get("character_id")))
            for r in (json.loads(scene.image_regions) if scene.image_regions else [])
            if r.get("prompt")  # FLUX için yazılmış listede şerit istemi yok
        ]
        # LoRA'lı karakterde benzerliği LoRA taşır; IP-Adapter kullanılmaz. LoRA bütün kareyi etkilediği için
        # çok karakterli sahnede kullanılmaz.
        lora = None if regions or flux else character_lora(session, scene.ref_character_id)
        job = flux_job(session, scene, prompt, aspect) if flux else comfy.ImageJob(
            with_trigger(prompt, lora[1]) if lora else prompt,
            SCENE_NEGATIVE,
            width,
            height,
            scene.image_seed,
            fast,
            None if lora else _reference(session, scene.ref_character_id),
            weight,
            out_width,
            out_height,
            lora=lora[0] if lora else None,
            regions=regions,
        )
        video_id = video.id
        refs = scene_references(session, scene)
        key, models = _gemini(session)
    try:
        data, error, unavailable = render(job), "", False
    except comfy.ComfyUnavailable as exc:
        data, error, unavailable = None, str(exc), True
    except comfy.ComfyError as exc:
        data, error, unavailable = None, str(exc), False
    verdict, note = image_check.review(key, models, data, refs, prompt) if data else (None, "")

    with Session(engine) as session:
        scene = session.get(Scene, scene_id)
        video = session.get(Video, video_id)
        if not scene or not video:
            return
        if data and verdict is False and scene.image_tries < image_check.MAX_RETRIES:
            # Hatalı görsel kaydedilmez; sahne başka tohumla sıraya döner (görseli paylaşanlar bekler).
            scene.image_tries += 1
            scene.image_seed = new_seed()
            scene.image_status, scene.image_check, scene.image_note = "bekliyor", "yeniden", note
            session.add(scene)
            session.commit()
            return
        if data:
            delete_file(scene.image_path)
            scene.image_path = save_bytes(data, f"videos/{video_id}/scenes", f"sahne_{scene.order}_{scene.image_seed}")
            scene.image_status = "hazir"
            scene.image_check = {True: "tamam", False: "uyari"}.get(verdict, "kontrolsuz")
            scene.image_note = note
        elif unavailable and video.status == "gorsel_uretiliyor":
            scene.image_status = "bekliyor"
            video.status, video.error = "gorsel_hatasi", error
        else:
            scene.image_status, scene.image_error = "hata", error
        session.add(scene)
        share_image(session, scene, data)
        finish_if_done(session, video)
        session.commit()


def share_image(session: Session, source: Scene, data: bytes | None) -> None:
    """Kaynak sahnenin görselini onu kullanan sahnelere kopyalar (her sahnenin kendi dosyası olur;
    biri yeniden üretilince diğerininki silinmez). Kaynak hata verdiyse onlar da hata olur."""
    for s in session.exec(
        select(Scene).where(Scene.video_id == source.video_id, Scene.image_from == source.order, Scene.id != source.id)
    ):
        if data:
            delete_file(s.image_path)
            s.image_path = save_bytes(data, f"videos/{source.video_id}/scenes", f"sahne_{s.order}_{source.image_seed}")
            s.image_status, s.image_error = "hazir", ""
        elif source.image_status == "hata":
            s.image_status, s.image_error = "hata", f"Görselini aldığı sahne {source.order} üretilemedi"
        else:
            s.image_status = source.image_status
        session.add(s)


def finish_if_done(session: Session, video: Video) -> None:
    if video.status != "gorsel_uretiliyor":
        return
    open_scenes = session.exec(
        select(Scene).where(Scene.video_id == video.id, Scene.image_status.in_(("bekliyor", "uretiliyor")))
    ).first()
    if not open_scenes:
        video.status = "storyboard_onayi"
        video.updated_at = now()
        session.add(video)


def recover_interrupted() -> None:
    with Session(engine) as session:
        for scene in session.exec(select(Scene).where(Scene.image_status == "uretiliyor")):
            scene.image_status = "bekliyor"
            session.add(scene)
        for cand in session.exec(select(CharacterCandidate).where(CharacterCandidate.status == "uretiliyor")):
            cand.status = "bekliyor"
            session.add(cand)
        session.commit()


def next_job(session: Session) -> tuple[str, int] | None:
    cand = session.exec(
        select(CharacterCandidate).where(CharacterCandidate.status == "bekliyor").order_by(CharacterCandidate.id)
    ).first()
    if cand:
        return "candidate", cand.id
    need_prompts = session.exec(
        select(Video)
        .join(Scene, Scene.video_id == Video.id)
        .where(Video.status == "gorsel_uretiliyor", Scene.image_prompt == "", Scene.image_from == 0)
        .order_by(Video.id)
    ).first()
    if need_prompts:
        return "prompts", need_prompts.id  # istemleri Gemini yazar, ekran kartı gerekmez
    # Bir video laptopta üretilirken diğerinin görselleri bekler: araya girince her geçişte FLUX ve LTX modelleri
    # yeniden yükleniyordu (29 Ekim). Videolar sırayla ilerler.
    if session.exec(select(Video).where(Video.status == "uretiliyor", Video.worker == "laptop")).first():
        return None
    scene = session.exec(
        select(Scene)
        .join(Video, Video.id == Scene.video_id)
        .where(Scene.image_status == "bekliyor", Scene.image_from == 0, Video.status.in_(ACTIVE_VIDEO_STATUSES))
        .order_by(Video.id, Scene.order)  # önce açılan video önce biter; updated_at her yeniden çizimde değişir
    ).first()
    if scene:
        return "scene", scene.id
    for video in session.exec(select(Video).where(Video.status == "gorsel_uretiliyor")):
        finish_if_done(session, video)
    session.commit()
    return None


def drawing_pending(session: Session) -> bool:
    """Çizilecek görsel var mı. Onay bekleyen storyboard yalnız yeniden üretilen sahne varsa sayılır."""
    if session.exec(select(Video).where(Video.status == "gorsel_uretiliyor")).first():
        return True
    if session.exec(select(CharacterCandidate).where(CharacterCandidate.status == "bekliyor")).first():
        return True
    return session.exec(
        select(Scene)
        .join(Video, Video.id == Scene.video_id)
        .where(Scene.image_status.in_(("bekliyor", "uretiliyor")), Video.status.in_(ACTIVE_VIDEO_STATUSES))
    ).first() is not None


_gpu_used = False


def tick() -> bool:
    global _gpu_used
    with Session(engine) as session:
        job = next_job(session)
    if job is not None and job[0] != "prompts" and power.busy_app():
        job = None  # arka plan modunda oyun/ağır uygulama açıkken görsel de beklesin
    if job is None:
        if _gpu_used:
            comfy.free_memory(job_base())
            _gpu_used = False
        return False
    kind, job_id = job
    if kind == "candidate":
        generate_candidate(job_id)
        _gpu_used = True
    elif kind == "scene":
        generate_scene(job_id)
        _gpu_used = True
    else:
        try:
            build_scene_prompts(job_id)
        except gemini.GeminiError as exc:
            with Session(engine) as session:
                video = session.get(Video, job_id)
                video.status, video.error = "gorsel_hatasi", f"Görsel istemleri yazılamadı: {exc}"
                session.add(video)
                session.commit()
    return True


async def run_forever() -> None:
    recover_interrupted()
    while True:
        worked = False
        try:
            worked = await asyncio.to_thread(tick)
        except Exception:  # döngü asla ölmemeli
            log.exception("Görsel işi başarısız")
        await asyncio.sleep(0 if worked else POLL_SECONDS)
