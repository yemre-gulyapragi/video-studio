from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlmodel import Session, select

from app import options, story
from app.db import get_session
from app.files import AUDIO_TYPES, delete_file, save_upload
from app.models import Character, Scene, Video, Workflow, now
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
    setting: str = ""
    description: str = ""
    speaker_character_id: Optional[int] = None
    line: str = ""
    emotion: str = ""
    camera: str = ""
    kind: str = "kamera"


class StoryIn(BaseModel):
    title: str = ""
    story_summary: str = ""
    scenes: list[SceneIn]


class RewriteIn(BaseModel):
    note: str = ""


def serialize(session: Session, v: Video, with_scenes: bool = False) -> dict:
    wf = session.get(Workflow, v.workflow_id)
    data = {
        **v.model_dump(),
        "workflow_name": wf.name if wf else "",
        "status_label": options.VIDEO_STATUSES.get(v.status, v.status),
        "missing": video_missing(session, v),
    }
    if with_scenes:
        names = {c.id: c.name for c in session.exec(select(Character)).all()}
        scenes = session.exec(select(Scene).where(Scene.video_id == v.id).order_by(Scene.order)).all()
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
    v.title = data.title.strip()
    v.story_summary = data.story_summary.strip()
    v.script = story.render_script(session, v)
    touch(v)
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/rewrite")
def rewrite_story(video_id: int, data: RewriteIn, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status not in ("hikaye_onayi", "hikaye_hatasi"):
        raise HTTPException(409, "Yalnızca onaylanmamış hikaye yeniden yazılır")
    v.story_note = data.note.strip()
    v.error = ""
    touch(v, "hikaye_yaziliyor")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/approve-story")
def approve_story(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status != "hikaye_onayi":
        raise HTTPException(409, "Video hikaye onayı aşamasında değil")
    if not session.exec(select(Scene).where(Scene.video_id == v.id)).first():
        raise HTTPException(409, "Onaylanacak sahne yok")
    v.script = story.render_script(session, v)
    touch(v, "storyboard_onayi")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/approve-storyboard")
def approve_storyboard(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status != "storyboard_onayi":
        raise HTTPException(409, "Video storyboard onayı aşamasında değil")
    v.music_brief = "Taslak müzik tarifi – Faz 4'te sistem duygu, tempo ve türe göre yazacak."
    touch(v, "hazir" if v.music_approved else "muzik_bekliyor")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/music")
def upload_music(
    video_id: int,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    v = get_or_404(session, video_id)
    if v.status not in ("muzik_bekliyor", "hazir"):
        raise HTTPException(409, "Müzik storyboard onayından sonra atanır")
    delete_file(v.music_path)
    v.music_path = save_upload(file, f"videos/{v.id}", AUDIO_TYPES)
    v.music_approved = True
    touch(v, "hazir")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/start")
def start_video(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    missing = video_missing(session, v)
    if missing:
        raise HTTPException(422, {"message": "Eksik alanlar var", "missing": missing})
    if v.status != "hazir":
        raise HTTPException(409, "Video kontrol ekranında değil")
    wf = session.get(Workflow, v.workflow_id)
    v.est_minutes = estimate_minutes(wf)
    v.worker = "laptop"
    touch(v, "kuyrukta")
    session.add(v)
    session.commit()
    session.refresh(v)
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/pause")
def pause_video(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status not in ("kuyrukta", "uretiliyor"):
        raise HTTPException(409, "Yalnızca kuyruktaki veya üretilen iş duraklatılır")
    touch(v, "duraklatildi")
    session.add(v)
    session.commit()
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/resume")
def resume_video(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status != "duraklatildi":
        raise HTTPException(409, "Video duraklatılmış değil")
    touch(v, "kuyrukta")
    session.add(v)
    session.commit()
    return serialize(session, v, with_scenes=True)


@router.post("/{video_id}/cancel")
def cancel_video(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status in ("tamamlandi", "iptal"):
        raise HTTPException(409, "Bu iş zaten bitmiş")
    touch(v, "iptal")
    session.add(v)
    session.commit()
    return serialize(session, v, with_scenes=True)


@router.delete("/{video_id}")
def delete_video(video_id: int, session: Session = Depends(get_session)):
    v = get_or_404(session, video_id)
    if v.status == "uretiliyor":
        raise HTTPException(409, "Üretilen işi silmeden önce duraklat veya iptal et")
    for s in session.exec(select(Scene).where(Scene.video_id == v.id)):
        session.delete(s)
    delete_file(v.music_path)
    session.delete(v)
    session.commit()
    return {"ok": True}
