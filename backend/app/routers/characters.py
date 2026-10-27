import shutil
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlmodel import Session, select

from app import cloud, imaging, voice
from app.db import UPLOAD_DIR, get_session
from app.files import AUDIO_TYPES, IMAGE_TYPES, delete_file, save_upload
from app.models import Character, CharacterCandidate, CharacterImage, Expense, Workflow, WorkflowCharacter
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
    candidates = session.exec(
        select(CharacterCandidate).where(CharacterCandidate.character_id == c.id).order_by(CharacterCandidate.id)
    ).all()
    minutes, cost = cloud.lora_estimate(session)
    return {
        **c.model_dump(),
        "lora_progress": cloud.lora_progress.get(c.id),
        "lora_estimate": {"minutes": minutes, "cost_tl": cost},
        "images": [{"id": i.id, "path": i.path, "view": i.view} for i in images],
        "candidates": [
            {"id": k.id, "style": k.style, "seed": k.seed, "view": k.view, "path": k.path, "status": k.status, "error": k.error}
            for k in candidates
        ],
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
    clear_candidates(session, c.id)
    for link in session.exec(select(WorkflowCharacter).where(WorkflowCharacter.character_id == c.id)):
        session.delete(link)
    for wf in session.exec(select(Workflow).where(Workflow.narrator_character_id == c.id)):
        wf.narrator_character_id = None
        session.add(wf)
    # Harcama aylık toplamda kalır; yalnızca karakter bağı kopar.
    for expense in session.exec(select(Expense).where(Expense.character_id == c.id)):
        expense.character_id = None
        session.add(expense)
    if c.lora_job_id:
        cloud.cancel_lora(session, c)
    delete_file(c.voice_path)
    delete_file(c.lora_path)
    session.delete(c)
    session.commit()
    return {"ok": True}


@router.post("/{character_id}/lora")
def train_lora(character_id: int, session: Session = Depends(get_session)):
    """Karakter LoRA'sını bulutta eğitir (ücretli). Bitince sahne görsellerinde kendiliğinden kullanılır."""
    c = get_or_404(session, character_id)
    if c.lora_status == "egitiliyor":
        raise HTTPException(409, "Bu karakterin LoRA eğitimi zaten sürüyor")
    try:
        cloud.start_lora(session, c)
    except cloud.CloudError as exc:
        raise HTTPException(422, str(exc))
    session.refresh(c)
    return serialize(session, c)


@router.delete("/{character_id}/lora")
def delete_lora(character_id: int, session: Session = Depends(get_session)):
    """Süren eğitimi iptal eder (varsa eski LoRA kalır); eğitim yoksa LoRA'yı siler."""
    c = get_or_404(session, character_id)
    if c.lora_status == "egitiliyor":
        cloud.cancel_lora(session, c)
    else:
        delete_file(c.lora_path)
        c.lora_path, c.lora_status, c.lora_error = None, "", ""
        session.add(c)
        session.commit()
    session.refresh(c)
    return serialize(session, c)


@router.post("/{character_id}/images")
def upload_image(
    character_id: int,
    file: UploadFile = File(...),
    view: str = "front",
    session: Session = Depends(get_session),
):
    c = get_or_404(session, character_id)
    if view not in VIEWS:
        raise HTTPException(400, "Açı front, side veya back olmalı")
    path = save_upload(file, f"characters/{c.id}", IMAGE_TYPES)
    if view != "front":
        for old in session.exec(select(CharacterImage).where(CharacterImage.character_id == c.id, CharacterImage.view == view)):
            delete_file(old.path)
            session.delete(old)
    session.add(CharacterImage(character_id=c.id, path=path, view=view))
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


class CandidatesIn(BaseModel):
    style: str = "3d"
    count: int = 4
    view: str = "front"  # front: tariften; side/back: ön fotoğraftan yan/arka görünüm


VIEWS = ("front", "side", "back")


@router.post("/{character_id}/candidates")
def create_candidates(character_id: int, data: CandidatesIn, session: Session = Depends(get_session)):
    c = get_or_404(session, character_id)
    if data.view not in VIEWS:
        raise HTTPException(400, "Açı front, side veya back olmalı")
    if data.view == "front" and not c.description.strip():
        raise HTTPException(400, "Aday üretmek için önce sabit tarifi yaz ve kaydet")
    if data.view != "front" and not imaging._reference(session, c.id):
        raise HTTPException(400, "Yan/arka görünüm için önce karakterin ön fotoğrafı olmalı")
    if data.style not in ("gercekci", "3d", "anime"):
        raise HTTPException(400, "Tarz gerçekçi, 3d veya anime olmalı")
    if data.view != "front":
        clear_candidates(session, c.id, keep_running=True, view=data.view)  # aynı açının eski adayları gider
    for _ in range(max(1, min(data.count, 8))):
        session.add(CharacterCandidate(character_id=c.id, style=data.style, seed=imaging.new_seed(), view=data.view))
    session.commit()
    return serialize(session, c)


@router.post("/{character_id}/candidates/{candidate_id}/choose")
def choose_candidate(character_id: int, candidate_id: int, session: Session = Depends(get_session)):
    c = get_or_404(session, character_id)
    cand = session.get(CharacterCandidate, candidate_id)
    if not cand or cand.character_id != c.id or cand.status != "hazir" or not cand.path:
        raise HTTPException(404, "Hazır aday bulunamadı")
    source = UPLOAD_DIR / cand.path
    target = source.parent.parent / (source.name if cand.view == "front" else f"{cand.view}_{source.name}")
    shutil.copyfile(source, target)
    if cand.view != "front":
        # Her açının tek fotoğrafı olur; yenisi seçilince eskisi silinir.
        for old in session.exec(select(CharacterImage).where(CharacterImage.character_id == c.id, CharacterImage.view == cand.view)):
            delete_file(old.path)
            session.delete(old)
    session.add(CharacterImage(character_id=c.id, path=target.relative_to(UPLOAD_DIR).as_posix(), view=cand.view))
    session.commit()
    return serialize(session, c)


def clear_candidates(session: Session, character_id: int, keep_running: bool = False, view: str = "") -> None:
    for cand in session.exec(select(CharacterCandidate).where(CharacterCandidate.character_id == character_id)):
        if keep_running and cand.status == "uretiliyor" or view and cand.view != view:
            continue
        delete_file(cand.path)
        session.delete(cand)


@router.delete("/{character_id}/candidates")
def delete_candidates(character_id: int, session: Session = Depends(get_session)):
    c = get_or_404(session, character_id)
    clear_candidates(session, c.id, keep_running=True)
    session.commit()
    return serialize(session, c)


PREVIEW_TEXT = {
    "tr": "Merhaba! Ben {name}. Bugün sana çok güzel bir hikaye anlatacağım.",
    "en": "Hi there! I'm {name}. Today I'm going to tell you a wonderful story.",
}


class PreviewIn(BaseModel):
    language: str = "tr"
    text: str = ""


@router.post("/{character_id}/voice-preview")
def voice_preview(character_id: int, data: PreviewIn, session: Session = Depends(get_session)):
    """Klonlanan sesle örnek cümle okutur. Model her seferinde yüklendiği için ~30 sn sürer."""
    c = get_or_404(session, character_id)
    if not c.voice_path or not (UPLOAD_DIR / c.voice_path).is_file():
        raise HTTPException(400, "Önce ses örneği yükle")
    language = data.language if data.language in PREVIEW_TEXT else "tr"
    text = data.text.strip()[:300] or PREVIEW_TEXT[language].format(name=c.name or "bir karakter")
    out_dir = UPLOAD_DIR / "characters" / str(c.id)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"onizleme_{language}.wav"
    item = {"id": c.id, "text": text, "voice": str(UPLOAD_DIR / c.voice_path), "out": str(out),
            "exaggeration": 0.5, "cfg": 0.5, "seed": 1}
    results: list[dict] = []
    session.close()
    try:
        voice.synthesize([item], language, results.append)
    except voice.VoiceError as exc:
        raise HTTPException(503, str(exc))
    if not results or not results[0].get("ok"):
        raise HTTPException(500, f"Ses üretilemedi: {results[0].get('error') if results else '?'}")
    return {"path": out.relative_to(UPLOAD_DIR).as_posix(), "duration": results[0]["duration"]}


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
