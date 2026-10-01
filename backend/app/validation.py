"""Zorunlu alan kontrolü. Eksik varsa üretim başlatılamaz."""

import math

from sqlmodel import Session, select

from app import options
from app.models import Character, CharacterImage, Video, Workflow, WorkflowCharacter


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


def estimate_minutes(wf: Workflow) -> int:
    """Laptop tahmini. Gerçek video klipler (Faz 5) eklenince sahne başına süreleri buraya girer."""
    if not wf.duration_sec:
        return 0
    scenes = math.ceil(wf.duration_sec / options.SECONDS_PER_SCENE)
    merge = wf.duration_sec * MERGE_SECONDS_PER_VIDEO_SECOND
    return math.ceil((FIXED_SECONDS + merge + scenes * (SECONDS_PER_LINE + SECONDS_PER_CLIP)) / 60)
