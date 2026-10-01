from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlmodel import Session, select

from app.db import get_session
from app.files import AUDIO_TYPES, IMAGE_TYPES, delete_file, save_upload
from app.models import Character, CharacterImage, Workflow, WorkflowCharacter
from app.validation import character_missing

router = APIRouter(prefix="/api/characters", tags=["karakterler"])


class CharacterIn(BaseModel):
    name: str = ""
    personality: str = ""
    description: str = ""
    creation_method: str = "foto"


def serialize(session: Session, c: Character) -> dict:
    images = session.exec(select(CharacterImage).where(CharacterImage.character_id == c.id)).all()
    workflow_ids = session.exec(
        select(WorkflowCharacter.workflow_id).where(WorkflowCharacter.character_id == c.id)
    ).all()
    return {
        **c.model_dump(),
        "images": [{"id": i.id, "path": i.path} for i in images],
        "workflow_ids": list(workflow_ids),
        "missing": character_missing(session, c),
    }


def get_or_404(session: Session, character_id: int) -> Character:
    c = session.get(Character, character_id)
    if not c:
        raise HTTPException(404, "Karakter bulunamadı")
    return c


@router.get("")
def list_characters(session: Session = Depends(get_session)):
    rows = session.exec(select(Character).order_by(Character.name)).all()
    return [serialize(session, c) for c in rows]


@router.get("/{character_id}")
def get_character(character_id: int, session: Session = Depends(get_session)):
    return serialize(session, get_or_404(session, character_id))


@router.post("")
def create_character(data: CharacterIn, session: Session = Depends(get_session)):
    c = Character(**data.model_dump())
    session.add(c)
    session.commit()
    session.refresh(c)
    return serialize(session, c)


@router.put("/{character_id}")
def update_character(character_id: int, data: CharacterIn, session: Session = Depends(get_session)):
    c = get_or_404(session, character_id)
    for key, value in data.model_dump().items():
        setattr(c, key, value)
    session.add(c)
    session.commit()
    session.refresh(c)
    return serialize(session, c)


@router.delete("/{character_id}")
def delete_character(character_id: int, session: Session = Depends(get_session)):
    c = get_or_404(session, character_id)
    for img in session.exec(select(CharacterImage).where(CharacterImage.character_id == c.id)):
        delete_file(img.path)
        session.delete(img)
    for link in session.exec(select(WorkflowCharacter).where(WorkflowCharacter.character_id == c.id)):
        session.delete(link)
    for wf in session.exec(select(Workflow).where(Workflow.narrator_character_id == c.id)):
        wf.narrator_character_id = None
        session.add(wf)
    delete_file(c.voice_path)
    session.delete(c)
    session.commit()
    return {"ok": True}


@router.post("/{character_id}/images")
def upload_image(
    character_id: int,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    c = get_or_404(session, character_id)
    path = save_upload(file, f"characters/{c.id}", IMAGE_TYPES)
    session.add(CharacterImage(character_id=c.id, path=path))
    session.commit()
    return serialize(session, c)


@router.delete("/{character_id}/images/{image_id}")
def delete_image(character_id: int, image_id: int, session: Session = Depends(get_session)):
    c = get_or_404(session, character_id)
    img: Optional[CharacterImage] = session.get(CharacterImage, image_id)
    if not img or img.character_id != c.id:
        raise HTTPException(404, "Görsel bulunamadı")
    delete_file(img.path)
    session.delete(img)
    session.commit()
    return serialize(session, c)


@router.post("/{character_id}/voice")
def upload_voice(
    character_id: int,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    c = get_or_404(session, character_id)
    delete_file(c.voice_path)
    c.voice_path = save_upload(file, f"characters/{c.id}", AUDIO_TYPES)
    session.add(c)
    session.commit()
    session.refresh(c)
    return serialize(session, c)
