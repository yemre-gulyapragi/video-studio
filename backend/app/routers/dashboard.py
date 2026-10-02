from fastapi import APIRouter, Depends
from sqlmodel import Session, func, select

from app import cloud, options
from app.db import get_session
from app.models import Video, Worker

router = APIRouter(prefix="/api", tags=["panel"])


@router.get("/options")
def get_options():
    return options.all_options()


@router.get("/health")
def health():
    return {"ok": True}


@router.get("/dashboard")
def dashboard(session: Session = Depends(get_session)):
    counts = dict(session.exec(select(Video.status, func.count()).group_by(Video.status)).all())
    spent, threshold, warn = cloud.month_spend(session)
    busy = counts.get("buluta_gonderildi", 0) > 0
    cloud.refresh_worker(session, busy)
    workers = session.exec(select(Worker)).all()
    return {
        "status_counts": counts,
        "waiting_approval": sum(
            counts.get(s, 0)
            for s in ("hikaye_onayi", "hikaye_hatasi", "gorsel_hatasi", "storyboard_onayi", "muzik_bekliyor", "hazir")
        ),
        "writing": counts.get("hikaye_yaziliyor", 0),
        "drawing": counts.get("gorsel_uretiliyor", 0),
        "in_queue": counts.get("kuyrukta", 0) + counts.get("uretiliyor", 0) + counts.get("buluta_gonderildi", 0),
        "in_cloud": counts.get("buluta_gonderildi", 0),
        "paused": counts.get("duraklatildi", 0),
        "done": counts.get("tamamlandi", 0),
        "month_cloud_cost_tl": spent,
        "cloud_warn_tl": threshold,
        "cloud_warn": warn,
        "workers": [w.model_dump() for w in workers],
    }
