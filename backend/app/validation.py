"""Zorunlu alan kontrolü. Eksik varsa üretim başlatılamaz."""

import math

from sqlmodel import Session, select

from app import options
from app.models import Character, CharacterImage, Scene, Video, Workflow, WorkflowCharacter


def character_missing(session: Session, character: Character) -> list[str]:
    missing = []
    has_image = session.exec(
        select(CharacterImage).where(CharacterImage.character_id == character.id)
    ).first()
    if not has_image:
        missing.append("referans görsel")
    if not character.description.strip():
        missing.append("sabit tarif")
    if not character.voice_path:
        missing.append("ses")
    return missing


def workflow_characters(session: Session, workflow_id: int) -> list[Character]:
    return list(
        session.exec(
            select(Character)
            .join(WorkflowCharacter, WorkflowCharacter.character_id == Character.id)
            .where(WorkflowCharacter.workflow_id == workflow_id)
        )
    )


def workflow_missing(session: Session, wf: Workflow) -> list[dict]:
    missing: list[dict] = []

    def need(field: str, label: str, ok: bool) -> None:
        if not ok:
            missing.append({"field": field, "label": label})

    need("name", "Workflow adı", bool(wf.name.strip()))
    need("platform", "Platform ve format", wf.platform in options.PLATFORMS)
    need("duration_sec", "Süre", wf.duration_sec in options.DURATIONS)
    need("language", "Dil", wf.language in options.LANGUAGES)
    need("style", "Görsel tarz", wf.style in options.STYLES)
    if wf.style == "ozel":
        need("custom_style", "Özel tarz tarifi", bool(wf.custom_style.strip()))
    need("content_type", "İçerik türü", wf.content_type in options.CONTENT_TYPES)
    if wf.content_type == "ingilizce":
        need("english_level", "İngilizce seviyesi", wf.english_level in options.ENGLISH_LEVELS)
        need("language", "Dil: yavaş İngilizce için İngilizce", wf.language == "en")
    need("narrator_mode", "Anlatıcı seçimi", wf.narrator_mode in options.NARRATOR_MODES)
    if wf.narrator_mode == "ayri":
        need("narrator_voice_path", "Anlatıcı ses örneği", bool(wf.narrator_voice_path))
    need("subtitle_style", "Altyazı stili", wf.subtitle_style in options.SUBTITLE_STYLES)
    need("general_prompt", "Genel prompt", bool(wf.general_prompt.strip()))
    need("scene_mode", "Sahne modu", wf.scene_mode in options.SCENE_MODES)
    need("output_dir", "Çıktı klasörü", bool(wf.output_dir.strip()))

    characters = workflow_characters(session, wf.id) if wf.id else []
    complete = [c for c in characters if not character_missing(session, c)]
    need("characters", "En az bir tam karakter (referans görsel + tarif + ses)", bool(complete))
    if wf.narrator_mode == "karakter":
        need(
            "narrator_character_id",
            "Anlatıcı karakter",
            any(c.id == wf.narrator_character_id for c in characters),
        )
    return missing


def video_missing(session: Session, video: Video) -> list[dict]:
    wf = session.get(Workflow, video.workflow_id)
    missing = workflow_missing(session, wf) if wf else [{"field": "workflow", "label": "Workflow"}]

    def need(field: str, label: str, ok: bool) -> None:
        if not ok:
            missing.append({"field": field, "label": label})

    need("topic", "Konu", bool(video.topic.strip()))
    need("story_mode", "Hikaye modu", video.story_mode in options.STORY_MODES)
    if video.story_mode == "manuel":
        need("manual_story", "Kendi hikayen", bool(video.manual_story.strip()))
    need("story_approved", "Hikaye onayı (Onay 1)", video.status not in options.STORY_STATUSES)
    need(
        "storyboard_approved",
        "Storyboard onayı (Onay 2)",
        video.status not in (*options.STORY_STATUSES, *options.STORYBOARD_STATUSES),
    )
    need("music_approved", "Müzik onayı", video.music_approved and bool(video.music_path))
    return missing


# 1 Ekim 2026'da RTX 4050 laptopta ölçüldü (5 sahne: ses 66, altyazı 6, klip 8, birleştirme 14 sn).
SECONDS_PER_LINE = 10  # Chatterbox, 14 kelimelik replik
SECONDS_PER_CLIP = 4  # FFmpeg kamera hareketi, 1080p, ~7 sn'lik sahne
FIXED_SECONDS = 45  # Chatterbox ve Whisper yüklemeleri
MERGE_SECONDS_PER_VIDEO_SECOND = 1.0  # altyazı yakma ve kodlama
# Faz 5 ölçümleri (aynı laptop): LTX 576x1024 kare başına ~0.42 sn (24 fps), model yükleme ~30 sn;
# MuseTalk yükleme ~30 sn ve konuşan sahne başına ~25 sn; basit ağız hareketi sahne başına ~11 sn.
LTX_SECONDS_PER_VIDEO_SECOND = 10
LTX_FIXED_SECONDS = 30
# Wan 2.2 5B GGUF Q8, 1280x704, RTX 4050 6 GB ölçümü (20 Ekim): 5 sn'lik klip (121 kare, 20 adım) 20 dk 20 sn.
WAN_SECONDS_PER_VIDEO_SECOND = 230
WAN_FIXED_SECONDS = 120
# Hızlı animasyon (FastWan LoRA, 4 adım), 24 Ekim ölçümü: 5 sn'lik klip 296-311 sn (VAE çözme dahil).
WAN_FAST_SECONDS_PER_VIDEO_SECOND = 62
# Çekim çekim modunda hareketli çekim başına (~5 sn klip) ve bir kerelik model yükleme.
# ltx23: 25 Ekim ölçümü 5,4 sn'lik klip ~7 dk; çekimler ~3 sn'ye inince (DG ritmi) kare sayısıyla orantılı tahmin.
VIDEO_SECONDS_PER_SHOT = {"ltx23": 260, "wan_hizli": 310, "wan": 1220, "ltx": 60}
VIDEO_FIXED_SECONDS = {"ltx23": 120, "wan_hizli": 60, "wan": 120, "ltx": 30}
LIPS_SECONDS = {"musetalk": (30, 25), "mouth": (5, 11)}  # (yükleme, konuşan sahne başına)
# Çekim çekim modu (23 Ekim ölçümü): 5 sn'lik kamera klibi 1080p ~1 sn; 70 klip 720p birleştirme 86 sn
# (iki kodlama: parçalar + altyazılı son geçiş). Kısa yavaş İngilizce replik Chatterbox'ta ~7 sn.
SHOT_SECONDS_PER_LINE = 7
SHOT_SECONDS_PER_CLIP = 1.5
SHOT_MERGE_SECONDS_PER_VIDEO_SECOND = 1.1
SHOT_OWN_IMAGE_SHARE = 0.55  # çekimlerin yaklaşık yarısı önceki görseli başka kadrajla kullanır
IMAGE_SECONDS = {"flux": 80, "sdxl": 20}  # görsel başına (laptop; FLUX 23 Ekim ölçümü 77 sn)


def image_minutes(wf: Workflow, scenes: list[Scene] | None = None, image_model: str = "sdxl") -> int:
    """Storyboard görselleri (üretimden önce, Onay 2'ye kadar). Sahneler biliniyorsa yalnızca bekleyenler."""
    if not wf.duration_sec:
        return 0
    if scenes is not None:
        todo = sum(1 for s in scenes if not s.image_from and s.image_status != "hazir")
    else:
        shot = wf.scene_mode == "cekim"
        count = math.ceil(wf.duration_sec / (options.SECONDS_PER_SHOT if shot else options.SECONDS_PER_SCENE))
        todo = math.ceil(count * SHOT_OWN_IMAGE_SHARE) if shot else count
    return math.ceil(todo * IMAGE_SECONDS.get(image_model, IMAGE_SECONDS["sdxl"]) / 60)


def shot_estimate_minutes(wf: Workflow, scenes: list[Scene] | None, video_model: str | None = None) -> int:
    count = len(scenes) if scenes else math.ceil(wf.duration_sec / options.SECONDS_PER_SHOT)
    lines = sum(bool(s.line.strip()) for s in scenes) if scenes else count
    videos = sum(s.kind == "video" for s in scenes) if scenes else math.ceil(count / 2)
    seconds = FIXED_SECONDS + lines * SHOT_SECONDS_PER_LINE + count * SHOT_SECONDS_PER_CLIP
    seconds += wf.duration_sec * SHOT_MERGE_SECONDS_PER_VIDEO_SECOND
    if videos:
        if video_model is None:
            from app.video_gen import current_model  # video_gen bu modülü içe aktarıyor

            video_model = current_model()
        seconds += VIDEO_FIXED_SECONDS.get(video_model, 0) + videos * VIDEO_SECONDS_PER_SHOT.get(video_model, 0)
    return math.ceil(seconds / 60)


def estimate_minutes(wf: Workflow, scenes: list[Scene] | None = None, video_model: str | None = None) -> int:
    """Laptop tahmini. Sahneler biliniyorsa video/kamera türü ve konuşan karakter sayısı onlardan alınır.
    video_model verilmezse ayarlardaki video modeli kullanılır."""
    if not wf.duration_sec:
        return 0
    if wf.scene_mode == "cekim":
        return shot_estimate_minutes(wf, scenes, video_model)
    if video_model is None:
        from app.video_gen import current_model  # video_gen bu modülü içe aktarıyor

        video_model = current_model()
    if video_model == "wan_hizli":
        fixed, per_second = WAN_FIXED_SECONDS, WAN_FAST_SECONDS_PER_VIDEO_SECOND
    elif video_model == "wan":
        fixed, per_second = WAN_FIXED_SECONDS, WAN_SECONDS_PER_VIDEO_SECOND
    else:
        fixed, per_second = LTX_FIXED_SECONDS, LTX_SECONDS_PER_VIDEO_SECOND
    if scenes:
        count = len(scenes)
        video = sum(s.kind == "video" for s in scenes)
        talking = sum(bool(s.speaker_character_id and s.line.strip()) for s in scenes)
    else:
        count = math.ceil(wf.duration_sec / options.SECONDS_PER_SCENE)
        video = count if wf.scene_mode == "tam" else math.ceil(count / 2)
        talking = math.ceil(count / 2)
    per_scene = wf.duration_sec / count
    seconds = FIXED_SECONDS + wf.duration_sec * MERGE_SECONDS_PER_VIDEO_SECOND
    seconds += count * SECONDS_PER_LINE + (count - video) * SECONDS_PER_CLIP
    if video:
        seconds += fixed + video * per_scene * per_second
    if talking:
        load, each = LIPS_SECONDS["musetalk" if wf.style == "gercekci" else "mouth"]
        seconds += load + talking * each
    return math.ceil(seconds / 60)
