import shutil
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlmodel import Session, select

from app import cloud, imaging, options, scenario, story, telegram_bot
from app.db import UPLOAD_DIR, get_session
from app.files import AUDIO_TYPES, delete_file, save_upload
from app.models import Character, MusicTrack, Scene, Video, Workflow, now
from app.routers.settings import read_all
from app.validation import estimate_minutes, video_missing

router = APIRouter(prefix="/api/videos", tags=["videolar"])


class VideoIn(BaseModel):
    workflow_id: int
    topic: str = ""
    story_mode: Optional[str] = None
    manual_story: str = ""


class BulkIn(BaseModel):
    workflow_id: int
    topics: list[str]
    story_mode: str = "ai"


class SceneIn(BaseModel):
    id: Optional[int] = None  # düzenlenen sahnenin kimliği (yeni eklenen sahnede yok)
    setting: str = ""
    description: str = ""
    speaker_character_id: Optional[int] = None
    line: str = ""
    emotion: str = ""
    camera: str = ""
    kind: str = "kamera"
    image_from: int = 0  # çekim çekim: görselini aldığı sahnenin ESKİ sırası; kaydederken yeni sıraya çevrilir
    shot: str = ""
    tag: str = ""
    motion: str = ""
    sfx: str = ""


class StoryIn(BaseModel):
    title: str = ""
    story_summary: str = ""
    scenes: list[SceneIn]


class RewriteIn(BaseModel):
    note: str = ""


def serialize(session: Session, v: Video, with_scenes: bool = False) -> dict:
    wf = session.get(Workflow, v.workflow_id)

    def track(track_id: Optional[int]) -> Optional[dict]:
        t = session.get(MusicTrack, track_id) if track_id else None
        return t.model_dump() if t else None

    laptop_min, cloud_min, cloud_cost = v.est_minutes, 0, 0.0
    scene_rows = (
        list(session.exec(select(Scene).where(Scene.video_id == v.id).order_by(Scene.order))) if with_scenes else None
    )
    if wf:
        laptop_min = estimate_minutes(wf, scene_rows)
        cloud_min, cloud_cost = cloud.estimate(session, laptop_min)
    data = {
        **v.model_dump(),
        "workflow_name": wf.name if wf else "",
        "status_label": options.VIDEO_STATUSES.get(v.status, v.status),
        "stage_label": options.PRODUCTION_STAGES.get(v.stage, ""),
        "missing": video_missing(session, v),
        "music_suggested": track(v.music_suggested_id),
        "music_track": track(v.music_track_id),
        "laptop_est_minutes": laptop_min,
        "cloud_est_minutes": cloud_min,
        "cloud_est_cost_tl": cloud_cost,
    }
    if with_scenes:
        spent, threshold, warn = cloud.month_spend(session)
        data["month_cloud_cost_tl"] = spent
        data["cloud_warn_tl"] = threshold
        data["cloud_warn"] = warn
        names = {c.id: c.name for c in session.exec(select(Character)).all()}
        scenes = scene_rows or []
        data["scenes"] = [
            {
                **s.model_dump(),
                "speaker_name": names.get(s.speaker_character_id, "")
                if s.speaker_character_id
                else (options.NARRATOR_LABEL if s.line else ""),
            }
            for s in scenes
        ]
    return data


def get_or_404(session: Session, video_id: int) -> Video:
    v = session.get(Video, video_id)
    if not v:
        raise HTTPException(404, "Video bulunamadı")
    return v


def touch(v: Video, status: Optional[str] = None) -> None:
    if status:
        v.status = status
    v.updated_at = now()


def create_one(session: Session, wf: Workflow, topic: str, story_mode: Optional[str], manual: str) -> Video:
    if story_mode == "manuel" and not manual.strip():
        raise HTTPException(400, "Kendim yazarım modunda hikaye metni boş olamaz")
    if story_mode == "senaryo":
        try:
            parsed = scenario.parse(manual, story.speaker_options(session, wf))
        except scenario.ScenarioError as exc:
            raise HTTPException(400, str(exc))
        topic = topic.strip() or parsed["title"]
    v = Video(workflow_id=wf.id, topic=topic.strip(), story_mode=story_mode, manual_story=manual)
    v.est_minutes = estimate_minutes(wf)
    session.add(v)
    return v


@router.get("")
def list_videos(
    workflow_id: Optional[int] = None,
    status: Optional[str] = None,
    session: Session = Depends(get_session),
):
    query = select(Video).order_by(Video.created_at.desc())
    if workflow_id:
        query = query.where(Video.workflow_id == workflow_id)
    if status:
        query = query.where(Video.status.in_(status.split(",")))
    return [serialize(session, v) for v in session.exec(query).all()]


@router.post("/resume-interrupted")
def resume_interrupted(session: Session = Depends(get_session)):
    """Açılışta "yarım kaldı" olan laptop işlerinin hepsi kalan parçadan devam eder."""
    videos = list(session.exec(select(Video).where(Video.status == "yarim_kaldi")))
    for v in videos:
        v.error = ""
        touch(v, "kuyrukta")
        session.add(v)
    session.commit()
    return {"resumed": len(videos)}


@router.get("/{video_id}")
def get_video(video_id: int, session: Session = Depends(get_session)):
    return serialize(session, get_or_404(session, video_id), with_scenes=True)


@router.post("")
def create_video(data: VideoIn, session: Session = Depends(get_session)):
    wf = session.get(Workflow, data.workflow_id)
    if not wf:
        raise HTTPException(404, "Workflow bulunamadı")
    v = create_one(session, wf, data.topic, data.story_mode, data.manual_story)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


class ScenarioCheckIn(BaseModel):
    workflow_id: int
    manual_story: str


@router.post("/check-scenario")
def check_scenario(data: ScenarioCheckIn, session: Session = Depends(get_session)):
    """Hazır senaryonun tarz kurallarına uyup uymadığı (uyarı listesi + Claude'a düzeltme istemi)."""
    wf = session.get(Workflow, data.workflow_id)
    if not wf:
        raise HTTPException(404, "Workflow bulunamadı")
    result = scenario.check(data.manual_story, story.scene_count(wf) if wf.scene_mode == "cekim" else 0,
                            learning=wf.content_type == "ingilizce")
    try:
        scenario.parse(data.manual_story, story.speaker_options(session, wf))
    except scenario.ScenarioError as exc:
        if str(exc) not in result["problems"]:  # bozuk JSON iki yerden de aynı hatayı verir
            result["problems"].insert(0, str(exc))
            result["fix_prompt"] = scenario.fix_prompt(result["problems"])
    return result


@router.post("/bulk")
def create_bulk(data: BulkIn, session: Session = Depends(get_session)):
    wf = session.get(Workflow, data.workflow_id)
    if not wf:
        raise HTTPException(404, "Workflow bulunamadı")
    topics = [t.strip() for t in data.topics if t.strip()]
    if not topics:
        raise HTTPException(400, "En az bir konu gir")
    videos = [create_one(session, wf, t, "ai", "") for t in topics]
    session.commit()
    return [serialize(session, v) for v in videos]


@router.put("/{video_id}/story")
def update_story(video_id: int, data: StoryIn, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status != "hikaye_onayi":
        raise HTTPException(409, "Senaryo yalnızca hikaye onayı aşamasında düzenlenir")
    if not data.scenes:
        raise HTTPException(400, "En az bir sahne olmalı")
    wf = session.get(Workflow, v.workflow_id)
    story.replace_scenes(session, v, wf, [s.model_dump() for s in data.scenes], by_name=False)
    old_card = v.telegram_message_id
    v.telegram_message_id = 0
    v.title = data.title.strip()
    v.story_summary = data.story_summary.strip()
    v.script = story.render_script(session, v)
    touch(v)
    session.add(v)
    session.commit()
    session.refresh(v)
    telegram_bot.close_card(old_card)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/rewrite")
def rewrite_story(video_id: int, data: RewriteIn, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status not in ("hikaye_onayi", "hikaye_hatasi"):
        raise HTTPException(409, "Yalnızca onaylanmamış hikaye yeniden yazılır")
    old_card = v.telegram_message_id
    v.story_note = data.note.strip()
    v.telegram_message_id = 0
    v.error = ""
    touch(v, "hikaye_yaziliyor")
    session.add(v)
    session.commit()
    session.refresh(v)
    telegram_bot.close_card(old_card)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/approve-story")
def approve_story(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status != "hikaye_onayi":
        raise HTTPException(409, "Video hikaye onayı aşamasında değil")
    scenes = session.exec(select(Scene).where(Scene.video_id == v.id)).all()
    if not scenes:
        raise HTTPException(409, "Onaylanacak sahne yok")
    for s in scenes:
        delete_file(s.image_path)
        s.image_path, s.image_prompt, s.image_error = None, "", ""
        s.image_seed, s.image_status = imaging.new_seed(), "bekliyor"
        s.image_check, s.image_note, s.image_tries = "", "", 0
        session.add(s)
    v.script = story.render_script(session, v)
    v.error = ""
    card = v.telegram_message_id
    touch(v, "gorsel_uretiliyor")
    session.add(v)
    session.commit()
    session.refresh(v)
    telegram_bot.close_card(card)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/back-to-story")
def back_to_story(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status not in options.STORYBOARD_STATUSES:
        raise HTTPException(409, "Video storyboard aşamasında değil")
    for s in session.exec(select(Scene).where(Scene.video_id == v.id)):
        if s.image_status in ("bekliyor", "uretiliyor"):
            s.image_status = "yok"
            session.add(s)
    v.error = ""
    touch(v, "hikaye_onayi")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/retry-images")
def retry_images(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status not in ("gorsel_hatasi", "storyboard_onayi"):
        raise HTTPException(409, "Yeniden denenecek görsel yok")
    for s in session.exec(select(Scene).where(Scene.video_id == v.id)):
        if s.image_status in ("hata", "yok"):
            s.image_status, s.image_error = "bekliyor", ""
            session.add(s)
    v.error = ""
    touch(v, "gorsel_uretiliyor")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


def storyboard_scene(session: Session, video_id: int, scene_id: int) -> tuple[Video, Scene]:
    v = get_or_404(session, video_id)
    if v.status not in options.STORYBOARD_STATUSES:
        raise HTTPException(409, "Sahne görselleri yalnızca storyboard aşamasında değişir")
    s = session.get(Scene, scene_id)
    if not s or s.video_id != v.id:
        raise HTTPException(404, "Sahne bulunamadı")
    return v, s


class SceneEditIn(BaseModel):
    kind: Optional[str] = None
    image_prompt: Optional[str] = None


@router.put("/{video_id}/scenes/{scene_id}")
def update_scene(video_id: int, scene_id: int, data: SceneEditIn, session: Session = Depends(get_session)):
    v, s = storyboard_scene(session, video_id, scene_id)
    if data.kind is not None:
        wf = session.get(Workflow, v.workflow_id)
        if data.kind not in ("video", "kamera"):
            raise HTTPException(400, "Sahne türü video veya kamera olmalı")
        if wf.scene_mode == "tam" and data.kind != "video":
            raise HTTPException(400, "Tam video modunda her sahne video kliptir")
        s.kind = data.kind
    if data.image_prompt is not None:
        s.image_prompt = data.image_prompt.strip()
    session.add(s)
    touch(v)
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


class RegenerateIn(BaseModel):
    image_prompt: Optional[str] = None
    keep_seed: bool = False


@router.post("/{video_id}/scenes/{scene_id}/regenerate")
def regenerate_scene(video_id: int, scene_id: int, data: RegenerateIn, session: Session = Depends(get_session)):
    v, s = storyboard_scene(session, video_id, scene_id)
    if s.image_status == "uretiliyor":
        raise HTTPException(409, "Bu sahne şu an üretiliyor")
    if data.image_prompt is not None and data.image_prompt.strip():
        s.image_prompt = data.image_prompt.strip()
    if not data.keep_seed:
        s.image_seed = imaging.new_seed()
    s.image_status, s.image_error = "bekliyor", ""
    s.image_check, s.image_note, s.image_tries = "", "", 0
    if s.image_from:
        # Başka sahnenin görselini kullanan çekim yeniden üretilince kendi görseline geçer.
        s.image_from = 0
        s.image_prompt = s.image_prompt or s.description
    session.add(s)
    for other in session.exec(select(Scene).where(Scene.video_id == v.id, Scene.image_from == s.order)):
        other.image_status, other.image_error = "bekliyor", ""
        session.add(other)
    if v.status == "gorsel_hatasi":
        v.error = ""
        v.status = "gorsel_uretiliyor"
    touch(v)
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/approve-storyboard")
def approve_storyboard(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status != "storyboard_onayi":
        raise HTTPException(409, "Video storyboard onayı aşamasında değil")
    not_ready = session.exec(
        select(Scene).where(Scene.video_id == v.id, Scene.image_status != "hazir")
    ).first()
    if not_ready:
        raise HTTPException(409, f"Sahne {not_ready.order} görseli hazır değil")
    v.music_brief = ""
    touch(v, "hazir" if v.music_approved else "muzik_bekliyor")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


def music_step(session: Session, video_id: int) -> Video:
    v = get_or_404(session, video_id)
    if v.status not in options.MUSIC_STATUSES:
        raise HTTPException(409, "Müzik storyboard onayından sonra, üretimden önce atanır")
    return v


def drop_own_music(v: Video) -> None:
    """Videoya elle atanmış dosyayı siler; kütüphane parçasına dokunmaz."""
    if v.music_track_id is None:
        delete_file(v.music_path)


@router.post("/{video_id}/music")
def upload_music(
    video_id: int,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    v = music_step(session, video_id)
    path = save_upload(file, f"videos/{v.id}", AUDIO_TYPES)
    drop_own_music(v)
    v.music_path, v.music_track_id, v.music_approved = path, None, True
    touch(v, "hazir")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


class MusicChoiceIn(BaseModel):
    track_id: int


@router.post("/{video_id}/music/approve")
def approve_music(video_id: int, data: MusicChoiceIn, session: Session = Depends(get_session)):
    v = music_step(session, video_id)
    track = session.get(MusicTrack, data.track_id)
    if not track:
        raise HTTPException(404, "Parça bulunamadı")
    drop_own_music(v)
    v.music_path, v.music_track_id, v.music_approved = track.path, track.id, True
    touch(v, "hazir")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/music/rebrief")
def rebrief_music(video_id: int, session: Session = Depends(get_session)):
    v = music_step(session, video_id)
    v.music_brief = ""
    touch(v)
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


OUTPUT_FILES = {"final.mp4", "kapak.jpg", "altyazi.srt", "baslik_aciklama.txt", "senaryo.txt"}


@router.get("/{video_id}/output/{name}")
def output_file(video_id: int, name: str, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    path = Path(v.output_path) / name if v.output_path else None
    if name not in OUTPUT_FILES or not path or not path.is_file():
        raise HTTPException(404, "Dosya bulunamadı")
    return FileResponse(path)


@router.post("/{video_id}/start")
def start_video(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    missing = video_missing(session, v)
    if missing:
        raise HTTPException(422, {"message": "Eksik alanlar var", "missing": missing})
    if v.status != "hazir":
        raise HTTPException(409, "Video kontrol ekranında değil")
    wf = session.get(Workflow, v.workflow_id)
    v.est_minutes = estimate_minutes(wf, list(session.exec(select(Scene).where(Scene.video_id == v.id))))
    v.est_cost_tl = 0.0
    v.progress, v.stage, v.error = 0.0, "", ""
    v.worker = "laptop"
    touch(v, "kuyrukta")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/cloud")
def send_cloud(video_id: int, session: Session = Depends(get_session)):
    """İşi baştan sona RunPod'a verir. Başlamış bir laptop işi taşınmaz."""
    v = get_or_404(session, video_id)
    if v.status != "hazir":
        raise HTTPException(409, "Buluta yalnızca kontrol ekranındaki iş gönderilir. Başlamış iş taşınmaz.")
    missing = video_missing(session, v)
    if missing:
        raise HTTPException(422, {"message": "Eksik alanlar var", "missing": missing})
    settings = read_all(session)
    if not settings["runpod_api_key"] or not cloud.ENDPOINT_RE.fullmatch(settings["runpod_endpoint_id"].strip()):
        raise HTTPException(422, "RunPod API anahtarı ve endpoint kimliği gerekli")
    wf = session.get(Workflow, v.workflow_id)
    scenes = list(session.exec(select(Scene).where(Scene.video_id == v.id)))
    minutes, cost = cloud.estimate(session, estimate_minutes(wf, scenes))
    v.worker = "runpod"
    v.est_minutes, v.est_cost_tl = minutes, cost
    v.cloud_job_id, v.cloud_exec_ms = "", 0
    v.progress, v.stage, v.error = 0.0, "", ""
    touch(v, "buluta_gonderildi")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/pause")
def pause_video(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status == "buluta_gonderildi":
        touch(v, "duraklatildi")
        session.add(v)
        session.commit()
        cloud.cancel_remote(v)
        return serialize(session, v, with_scenes=True)
    if v.status not in ("kuyrukta", "uretiliyor"):
        raise HTTPException(409, "Yalnızca kuyruktaki veya üretilen iş duraklatılır")
    touch(v, "duraklatildi")
    session.add(v)
    session.commit()
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/resume")
def resume_video(video_id: int, session: Session = Depends(get_session)):
    """Duraklatılan veya hata veren iş aynı işçide devam eder. Bulut işi laptoba dönmez."""
    v = get_or_404(session, video_id)
    if v.status not in ("duraklatildi", "hata", "yarim_kaldi"):
        raise HTTPException(409, "Video duraklatılmış değil")
    v.error = ""
    missing = session.exec(
        select(Scene).where(Scene.video_id == v.id, Scene.image_status.in_(("yok", "hata")))
    ).all()
    if missing and v.worker != "runpod":
        # Görselleri silinip yeniden çizilecek video (scripts/ev_ici_yenile.py): önce görseller, sonra
        # otomatik onayla üretim. Doğrudan kuyruğa girse görselsiz çekimlerle üretime başlardı.
        for s in missing:
            s.image_status, s.image_error = "bekliyor", ""
            session.add(s)
        touch(v, "gorsel_uretiliyor")
        session.add(v)
        session.commit()
        return serialize(session, v, with_scenes=True)
    if v.worker == "runpod":
        v.cloud_job_id = ""
        v.progress, v.stage = 0.0, ""
        touch(v, "buluta_gonderildi")
    else:
        touch(v, "kuyrukta")
    session.add(v)
    session.commit()
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/cancel")
def cancel_video(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status in ("tamamlandi", "iptal"):
        raise HTTPException(409, "Bu iş zaten bitmiş")
    if v.worker == "runpod":
        cloud.cancel_remote(v)
    touch(v, "iptal")
    session.add(v)
    session.commit()
    return serialize(session, v, with_scenes=True)


@router.delete("/{video_id}")
def delete_video(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status in ("uretiliyor", "buluta_gonderildi"):
        raise HTTPException(409, "Üretilen işi silmeden önce duraklat veya iptal et")
    for s in session.exec(select(Scene).where(Scene.video_id == v.id)):
        session.delete(s)
    drop_own_music(v)
    session.delete(v)
    session.commit()
    shutil.rmtree(UPLOAD_DIR / "videos" / str(video_id), ignore_errors=True)
    return {"ok": True}
