from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlmodel import Session, select

from app import media, options
from app.db import UPLOAD_DIR, get_session
from app.files import AUDIO_TYPES, delete_file, save_upload
from app.models import MusicTrack, Video

router = APIRouter(prefix="/api/music", tags=["müzik"])

FINISHED = ("tamamlandi", "iptal")


class TrackIn(BaseModel):
    title: str = ""
    mood: str = ""
    tempo: str = ""
    genre: str = ""


def check_tags(mood: str, tempo: str) -> None:
    if mood and mood not in options.MUSIC_MOODS:
        raise HTTPException(400, "Bilinmeyen duygu etiketi")
    if tempo and tempo not in options.MUSIC_TEMPOS:
        raise HTTPException(400, "Bilinmeyen tempo")


def serialize(session: Session, t: MusicTrack) -> dict:
    used = session.exec(select(Video.id).where(Video.music_track_id == t.id)).all()
    return {**t.model_dump(), "used_by": len(used)}


def get_or_404(session: Session, track_id: int) -> MusicTrack:
    t = session.get(MusicTrack, track_id)
    if not t:
        raise HTTPException(404, "Parça bulunamadı")
    return t


@router.get("")
def list_tracks(session: Session = Depends(get_session)):
    return [serialize(session, t) for t in session.exec(select(MusicTrack).order_by(MusicTrack.id.desc()))]


@router.post("")
def upload_track(
    file: UploadFile = File(...),
    title: str = Form(""),
    mood: str = Form(""),
    tempo: str = Form(""),
    genre: str = Form(""),
    session: Session = Depends(get_session),
):
    check_tags(mood, tempo)
    path = save_upload(file, "music", AUDIO_TYPES)
    try:
        duration = media.probe_duration(UPLOAD_DIR / path)
    except media.MediaError:
        duration = 0.0
    stem = (file.filename or "parça").rsplit(".", 1)[0]
    t = MusicTrack(path=path, title=title.strip() or stem, mood=mood, tempo=tempo, genre=genre.strip(), duration_sec=duration)
    session.add(t)
    session.commit()
    session.refresh(t)
    return serialize(session, t)


@router.put("/{track_id}")
def update_track(track_id: int, data: TrackIn, session: Session = Depends(get_session)):
    t = get_or_404(session, track_id)
    check_tags(data.mood, data.tempo)
    t.title, t.mood, t.tempo, t.genre = data.title.strip() or t.title, data.mood, data.tempo, data.genre.strip()
    session.add(t)
    session.commit()
    session.refresh(t)
    return serialize(session, t)


@router.delete("/{track_id}")
def delete_track(track_id: int, session: Session = Depends(get_session)):
    t = get_or_404(session, track_id)
    for v in session.exec(select(Video).where(Video.music_track_id == t.id)):
        if v.status in ("kuyrukta", "uretiliyor", "duraklatildi", "yarim_kaldi", "hata"):
            raise HTTPException(409, f"Bu parça üretime girmiş bir videoda kullanılıyor: {v.topic}")
    for v in session.exec(select(Video).where((Video.music_track_id == t.id) | (Video.music_suggested_id == t.id))):
        if v.music_suggested_id == t.id:
            v.music_suggested_id = None
        if v.music_track_id == t.id:
            v.music_track_id = None
            if v.status not in FINISHED:
                v.music_path, v.music_approved = None, False
                if v.status == "hazir":
                    v.status = "muzik_bekliyor"
        session.add(v)
    delete_file(t.path)
    session.delete(t)
    session.commit()
    return {"ok": True}
