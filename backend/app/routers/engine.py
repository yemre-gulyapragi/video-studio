import asyncio

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from app import comfy, comfy_process, media, voice
from app.db import get_session
from app.routers.settings import read_all

router = APIRouter(prefix="/api/engine", tags=["motor"])


def base_url(session: Session) -> str:
    return read_all(session)["comfyui_url"].rstrip("/")


@router.get("")
def engine_status(session: Session = Depends(get_session)):
    base = base_url(session)
    running = comfy.is_up(base)
    return {
        "installed": comfy_process.installed(),
        "models": comfy_process.model_status(),
        "running": running,
        "started_here": comfy_process.running_here(),
        "ipadapter_node": comfy.has_node(base, "IPAdapterAdvanced") if running else None,
        "url": base,
    }


@router.post("/start")
async def engine_start(session: Session = Depends(get_session)):
    base = base_url(session)
    try:
        await asyncio.to_thread(comfy_process.ensure_running, base)
    except comfy.ComfyUnavailable as exc:
        raise HTTPException(503, str(exc))
    return engine_status(session)


@router.post("/stop")
def engine_stop(session: Session = Depends(get_session)):
    comfy_process.stop()
    return engine_status(session)


@router.get("/voice")
def voice_status():
    return {
        "installed": voice.installed(),
        "models": voice.model_status(),
        "ffmpeg": media.tool() is not None and media.tool("ffprobe") is not None,
    }
