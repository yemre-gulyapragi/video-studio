import re
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.db import UPLOAD_DIR

IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_TYPES = {".wav", ".mp3", ".flac", ".ogg", ".m4a"}


def save_upload(upload: UploadFile, subdir: str, allowed: set[str]) -> str:
    """Dosyayı data/uploads/<subdir>/ altına kaydeder ve uploads klasörüne göre yolunu döner."""
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, f"Desteklenmeyen dosya türü: {suffix or 'yok'}")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(upload.filename or "dosya").stem)[:40]
    target_dir = UPLOAD_DIR / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{uuid.uuid4().hex[:8]}_{stem}{suffix}"
    with target.open("wb") as out:
        while chunk := upload.file.read(1024 * 1024):
            out.write(chunk)
    return target.relative_to(UPLOAD_DIR).as_posix()


def save_bytes(data: bytes, subdir: str, stem: str, suffix: str = ".png") -> str:
    target_dir = UPLOAD_DIR / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{uuid.uuid4().hex[:8]}_{stem}{suffix}"
    target.write_bytes(data)
    return target.relative_to(UPLOAD_DIR).as_posix()


def delete_file(rel_path: str | None) -> None:
    if not rel_path:
        return
    path = (UPLOAD_DIR / rel_path).resolve()
    if UPLOAD_DIR in path.parents and path.is_file():
        path.unlink()
