"""Sahte (mock) laptop işçisi. Gerçek model yok; sahneleri sırayla tamamlar.

Faz 4 ve 5'te her sahne adımı gerçek üretimle değişecek. Durum makinesi aynı kalır.
"""

import asyncio
import logging
import re
from datetime import datetime
from pathlib import Path

from sqlmodel import Session, select

from app.db import engine
from app.models import Scene, Video, Worker, Workflow, now

log = logging.getLogger("videostudio.worker")
TICK_SECONDS = 1.5


def slug(text: str) -> str:
    text = text.replace("İ", "i").lower()
    for src, dst in zip("çğıöşüâî", "cgiosuai"):
        text = text.replace(src, dst)
    return re.sub(r"[^a-z0-9]+", "-", text)[:60].strip("-") or "video"


def ensure_laptop_worker(session: Session) -> Worker:
    worker = session.exec(select(Worker).where(Worker.kind == "laptop")).first()
    if not worker:
        worker = Worker(kind="laptop")
        session.add(worker)
        session.commit()
        session.refresh(worker)
    return worker


def recover_interrupted() -> None:
    """Uygulama kapanırken üretimde kalan işler kuyruğa döner ve kalan sahneden devam eder."""
    with Session(engine) as session:
        for v in session.exec(select(Video).where(Video.status == "uretiliyor")):
            v.status = "kuyrukta"
            session.add(v)
        worker = ensure_laptop_worker(session)
        worker.status = "bosta"
        session.add(worker)
        session.commit()


def finish(session: Session, v: Video) -> None:
    wf = session.get(Workflow, v.workflow_id)
    folder = Path(wf.output_dir) / slug(wf.name) / f"{datetime.now():%Y-%m-%d}_{slug(v.topic)}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "senaryo.txt").write_text(v.script, encoding="utf-8")
        v.output_path = str(folder)
        v.status = "tamamlandi"
    except OSError as exc:
        v.status = "hata"
        v.error = f"Çıktı klasörüne yazılamadı: {exc}"
    v.progress = 1.0


def tick() -> None:
    with Session(engine) as session:
        worker = ensure_laptop_worker(session)
        v = session.exec(select(Video).where(Video.status == "uretiliyor")).first()
        if not v:
            v = session.exec(
                select(Video).where(Video.status == "kuyrukta").order_by(Video.updated_at)
            ).first()
            if v:
                v.status = "uretiliyor"
        worker.last_seen = now()
        worker.status = "aktif" if v else "bosta"
        session.add(worker)
        if not v:
            session.commit()
            return

        scenes = session.exec(select(Scene).where(Scene.video_id == v.id).order_by(Scene.order)).all()
        pending = [s for s in scenes if s.status != "tamamlandi"]
        if pending:
            pending[0].status = "tamamlandi"
            session.add(pending[0])
        done = len(scenes) - len(pending) + (1 if pending else 0)
        v.progress = done / len(scenes) if scenes else 1.0
        if len(pending) <= 1:
            finish(session, v)
        v.updated_at = now()
        session.add(v)
        session.commit()


async def run_forever() -> None:
    recover_interrupted()
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:  # işçi asla ölmemeli
            log.exception("Mock işçi adımı başarısız")
        await asyncio.sleep(TICK_SECONDS)
