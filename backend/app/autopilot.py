"""Otomatik onay: hazır senaryoyla açılan video kullanıcıya sormadan üretime kadar ilerler.

Hikaye onayı -> görseller -> storyboard onayı -> önerilen müzik -> "Üretimi başlat". Ayar: auto_approve.
Görsel hatası (Gemini / ComfyUI yanıt vermedi ya da tek görsel üretilemedi) RETRY_WAIT_SECONDS sonra
en çok IMAGE_RETRIES kez yeniden denenir (gece kimse başında değil); yine olmazsa video kullanıcıyı bekler.
Kütüphanede müzik yoksa müzik onayında bekler.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlmodel import Session, select

from app.db import engine
from app.models import Scene, Video, now
from app.routers.settings import read_all

log = logging.getLogger(__name__)

POLL_SECONDS = 10
IMAGE_RETRIES = 6
RETRY_WAIT_SECONDS = 300
STEP_STATUSES = ("hikaye_onayi", "gorsel_hatasi", "storyboard_onayi", "muzik_bekliyor", "hazir")
_image_retries: dict[int, int] = {}


def enabled(session: Session) -> bool:
    return read_all(session).get("auto_approve") != "false"


def as_aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)  # SQLite saat dilimini düşürür


def step(session: Session, video: Video) -> bool:
    """Videoyu bir adım ilerletir; ilerlediyse True."""
    from app.routers import videos as api  # router modülü bu modülden önce yüklenmeli

    if video.status == "hikaye_onayi":
        api.approve_story(video.id, session)
        return True
    if video.status in ("gorsel_hatasi", "storyboard_onayi"):
        failed = session.exec(
            select(Scene).where(Scene.video_id == video.id, Scene.image_status != "hazir")
        ).first()
        if video.status == "storyboard_onayi" and not failed:
            api.approve_storyboard(video.id, session)
            return True
        tries = _image_retries.get(video.id, 0)
        waited = now() - as_aware(video.updated_at) >= timedelta(seconds=RETRY_WAIT_SECONDS)
        if tries >= IMAGE_RETRIES or not waited:
            return False
        _image_retries[video.id] = tries + 1
        log.info("Otomatik onay: video %s görselleri yeniden deneniyor (%s)", video.id, tries + 1)
        api.retry_images(video.id, session)
        return True
    if video.status == "muzik_bekliyor":
        if not video.music_brief or not video.music_suggested_id:
            return False  # tarif henüz yazılmadı ya da kütüphanede parça yok
        api.approve_music(video.id, api.MusicChoiceIn(track_id=video.music_suggested_id), session)
        return True
    if video.status == "hazir":
        api.start_video(video.id, session)
        _image_retries.pop(video.id, None)
        return True
    return False


def tick() -> bool:
    with Session(engine) as session:
        if not enabled(session):
            return False
        ids = [v.id for v in session.exec(
            select(Video).where(Video.story_mode == "senaryo", Video.status.in_(STEP_STATUSES), Video.worker == "laptop")
            .order_by(Video.updated_at)
        )]
    worked = False
    for video_id in ids:
        with Session(engine) as session:
            video = session.get(Video, video_id)
            if not video:
                continue
            try:
                worked |= step(session, video)
            except HTTPException as exc:  # ör. eksik alan: video kullanıcıyı bekler
                log.warning("Otomatik onay: video %s ilerlemedi: %s", video_id, exc.detail)
    return worked


async def run_forever() -> None:
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:  # döngü asla ölmemeli
            log.exception("Otomatik onay adımı başarısız")
        await asyncio.sleep(POLL_SECONDS)
