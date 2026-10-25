import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import autopilot, cloud, comfy_process, imaging, omniroute_process, story, telegram_bot, worker
from app.db import ROOT_DIR, UPLOAD_DIR, init_db
from app.routers import characters, dashboard, engine, music, settings, videos, workflows

FRONTEND_DIR = Path(os.environ.get("VS_FRONTEND_DIR", ROOT_DIR / "frontend" / "out"))


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    omniroute_process.start()
    tasks = [
        asyncio.create_task(worker.run_forever()),
        asyncio.create_task(story.run_forever()),
        asyncio.create_task(imaging.run_forever()),
        asyncio.create_task(cloud.run_forever()),
        asyncio.create_task(telegram_bot.run_forever()),
        asyncio.create_task(autopilot.run_forever()),
    ]
    yield
    for task in tasks:
        task.cancel()
    comfy_process.stop()
    omniroute_process.stop()


app = FastAPI(title="Video Studio", lifespan=lifespan)

# Yalnızca geliştirme sırasında Next.js dev sunucusu (3000) için.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (dashboard, workflows, characters, videos, settings, engine, music):
    app.include_router(r.router)

app.mount("/files", StaticFiles(directory=UPLOAD_DIR), name="files")

if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
