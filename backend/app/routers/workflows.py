from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlmodel import Session, select

from app.db import get_session
from app.files import AUDIO_TYPES, delete_file, save_upload
from app.models import Video, Workflow, WorkflowCharacter, now
from app.validation import estimate_minutes, image_minutes, workflow_characters, workflow_missing

router = APIRouter(prefix="/api/workflows", tags=["workflowlar"])


class WorkflowIn(BaseModel):
    name: str = ""
    platform: Optional[str] = None
    duration_sec: Optional[int] = None
    language: Optional[str] = None
    style: Optional[str] = None
    custom_style: str = ""
    content_type: Optional[str] = None
    narrator_mode: Optional[str] = None
    narrator_character_id: Optional[int] = None
    subtitle_style: Optional[str] = None
    general_prompt: str = ""
    scene_mode: str = "karma"
    english_level: str = "A2"
    output_dir: str = ""
    character_ids: list[int] = []


def serialize(session: Session, wf: Workflow) -> dict:
    characters = workflow_characters(session, wf.id)
    video_count = len(session.exec(select(Video.id).where(Video.workflow_id == wf.id)).all())
    return {
        **wf.model_dump(),
        "character_ids": [c.id for c in characters],
        "character_names": [c.name for c in characters],
        "missing": workflow_missing(session, wf),
        "est_minutes": estimate_minutes(wf),
        "est_image_minutes": image_minutes(wf, image_model=_image_model()),
        "video_count": video_count,
    }


def _image_model() -> str:
    from app.imaging import current_image_model  # imaging bu modülü dolaylı içe aktarıyor

    return current_image_model()


def get_or_404(session: Session, workflow_id: int) -> Workflow:
    wf = session.get(Workflow, workflow_id)
    if not wf:
        raise HTTPException(404, "Workflow bulunamadı")
    return wf


def set_characters(session: Session, wf: Workflow, character_ids: list[int]) -> None:
    for link in session.exec(select(WorkflowCharacter).where(WorkflowCharacter.workflow_id == wf.id)):
        session.delete(link)
    session.flush()
    for cid in dict.fromkeys(character_ids):
        session.add(WorkflowCharacter(workflow_id=wf.id, character_id=cid))


@router.get("")
def list_workflows(session: Session = Depends(get_session)):
    rows = session.exec(select(Workflow).order_by(Workflow.updated_at.desc())).all()
    return [serialize(session, wf) for wf in rows]


@router.get("/{workflow_id}")
def get_workflow(workflow_id: int, session: Session = Depends(get_session)):
    return serialize(session, get_or_404(session, workflow_id))


@router.post("")
def create_workflow(data: WorkflowIn, session: Session = Depends(get_session)):
    payload = data.model_dump(exclude={"character_ids"})
    wf = Workflow(**payload)
    session.add(wf)
    session.commit()
    session.refresh(wf)
    set_characters(session, wf, data.character_ids)
    session.commit()
    return serialize(session, wf)


@router.put("/{workflow_id}")
def update_workflow(workflow_id: int, data: WorkflowIn, session: Session = Depends(get_session)):
    wf = get_or_404(session, workflow_id)
    for key, value in data.model_dump(exclude={"character_ids"}).items():
        setattr(wf, key, value)
    wf.updated_at = now()
    session.add(wf)
    set_characters(session, wf, data.character_ids)
    session.commit()
    session.refresh(wf)
    return serialize(session, wf)


@router.post("/{workflow_id}/duplicate")
def duplicate_workflow(workflow_id: int, session: Session = Depends(get_session)):
    wf = get_or_404(session, workflow_id)
    copy_data = wf.model_dump(exclude={"id", "created_at", "updated_at", "narrator_voice_path"})
    copy_data["name"] = f"{wf.name} (kopya)"
    copy = Workflow(**copy_data)
    session.add(copy)
    session.commit()
    session.refresh(copy)
    set_characters(session, copy, [c.id for c in workflow_characters(session, wf.id)])
    session.commit()
    return serialize(session, copy)


@router.delete("/{workflow_id}")
def delete_workflow(workflow_id: int, session: Session = Depends(get_session)):
    wf = get_or_404(session, workflow_id)
    if session.exec(select(Video).where(Video.workflow_id == wf.id)).first():
        raise HTTPException(409, "Bu workflow'a bağlı videolar var. Önce videoları sil.")
    set_characters(session, wf, [])
    delete_file(wf.narrator_voice_path)
    session.delete(wf)
    session.commit()
    return {"ok": True}


@router.post("/{workflow_id}/narrator-voice")
def upload_narrator_voice(
    workflow_id: int,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    wf = get_or_404(session, workflow_id)
    delete_file(wf.narrator_voice_path)
    wf.narrator_voice_path = save_upload(file, f"workflows/{wf.id}", AUDIO_TYPES)
    session.add(wf)
    session.commit()
    session.refresh(wf)
    return serialize(session, wf)
