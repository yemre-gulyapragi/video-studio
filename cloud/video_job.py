"""Bulutta tek video işi: paketi geçici bir veritabanına yazar ve laptoptaki üretim kodunu çalıştırır.

Kullanım:  python video_job.py <iş klasörü>     (handler.py çağırır; paket <iş klasörü>/paket altındadır)
Her iş ayrı süreçte çalışır; veritabanı ve dosyalar iş klasöründedir, iş bitince silinir.
Çıktı: `@@ {json}` satırları (progress, error, done).
"""

import json
import os
import shutil
import sys
from pathlib import Path

WORK = Path(sys.argv[1]).resolve()
os.environ["VS_DATA_DIR"] = str(WORK / "data")
BACKEND = Path(os.environ.get("VS_BACKEND_DIR", Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(BACKEND))

from sqlmodel import Session  # noqa: E402

from app import comfy, comfy_process, media, voice, worker  # noqa: E402
from app.db import UPLOAD_DIR, engine, init_db  # noqa: E402
from app.models import (  # noqa: E402
    Character, CharacterImage, Scene, Setting, Video, Workflow, WorkflowCharacter,
)


def emit(msg: dict) -> None:
    print("@@ " + json.dumps(msg, ensure_ascii=False), flush=True)


def rel(name: str | None) -> str | None:
    return f"paket/{name}" if name else None


def load(manifest: dict) -> int:
    init_db()
    shutil.move(str(WORK / "paket"), UPLOAD_DIR / "paket")
    platform = manifest.get("platform") or {}
    with Session(engine) as session:
        # Bulut imajında yalnızca LTX var (Wan eklenene kadar).
        session.add(Setting(key="video_model", value="ltx"))
        for key in ("music_volume", "voice_exaggeration", "image_quality"):
            if manifest.get(key) is not None:
                session.add(Setting(key=key, value=str(manifest[key])))
        for c in manifest.get("characters") or []:
            session.add(Character(
                id=c["id"], name=c.get("name", ""), personality=c.get("personality", ""),
                description=c.get("description", ""), prompt_en=c.get("prompt_en", ""),
                prompt_src=c.get("description", ""), voice_path=rel(c.get("voice")),
            ))
            for image in c.get("images") or []:
                session.add(CharacterImage(character_id=c["id"], path=rel(image)))
        session.flush()
        wf = Workflow(
            name=manifest.get("workflow_name") or "bulut",
            platform=platform.get("key"),
            duration_sec=manifest.get("duration_sec"),
            language=manifest.get("language"),
            style=manifest.get("style"),
            custom_style=manifest.get("custom_style") or "",
            content_type=manifest.get("content_type"),
            narrator_mode=manifest.get("narrator_mode"),
            narrator_character_id=manifest.get("narrator_character_id"),
            narrator_voice_path=rel(manifest.get("narrator_voice")),
            subtitle_style=manifest.get("subtitle_style"),
            general_prompt=manifest.get("general_prompt") or "",
            scene_mode=manifest.get("scene_mode") or "karma",
            output_dir=str(WORK / "cikti"),
        )
        session.add(wf)
        session.flush()
        for c in manifest.get("characters") or []:
            session.add(WorkflowCharacter(workflow_id=wf.id, character_id=c["id"]))
        video = Video(
            id=manifest["video_id"], workflow_id=wf.id, topic=manifest.get("topic", ""),
            title=manifest.get("title", ""), script=manifest.get("script", ""),
            publish_text=manifest.get("publish_text", ""), music_path=rel(manifest.get("music")),
            music_approved=True, status="uretiliyor", worker="laptop",
        )
        session.add(video)
        for s in manifest.get("scenes") or []:
            session.add(Scene(
                video_id=video.id, order=s["order"], setting=s.get("setting", ""),
                description=s.get("description", ""), speaker_character_id=s.get("speaker_character_id"),
                line=s.get("line", ""), emotion=s.get("emotion", ""), camera=s.get("camera", ""),
                kind=s.get("kind", "kamera"), image_prompt=s.get("image_prompt", ""),
                video_prompt=s.get("video_prompt", ""), image_seed=s.get("seed") or 0,
                image_status="hazir", image_path=rel(s.get("image")),
            ))
        session.commit()
        return video.id


def produce(video_id: int) -> dict | None:
    job = worker.Job(video_id)
    last = None
    while True:
        with Session(engine) as session:
            v = session.get(Video, video_id)
            status, stage, progress = v.status, v.stage, v.progress
            error, folder, duration = v.error, v.output_path, v.duration_sec
        if (stage, progress) != last:
            emit({"type": "progress", "stage": stage, "progress": progress})
            last = (stage, progress)
        if status == "tamamlandi":
            return {"type": "done", "folder": folder, "duration_sec": duration}
        if status != "uretiliyor":
            emit({"type": "error", "message": error or f"Üretim durdu ({status})"})
            return None
        try:
            job.step()
        except worker.Stopped:
            emit({"type": "error", "message": "Üretim durduruldu"})
            return None
        except (voice.VoiceError, media.MediaError, comfy.ComfyError, OSError) as exc:
            emit({"type": "error", "message": str(exc)[:1000]})
            return None


def dump_logs() -> None:
    """Motor günlükleri iş klasörüyle silinir; sonu RunPod günlüğüne yazılır."""
    for log in sorted(Path(os.environ["VS_DATA_DIR"]).glob("*.log")):
        print(f"--- {log.name} ---\n{log.read_text(encoding='utf-8', errors='replace')[-4000:]}", flush=True)


def main() -> int:
    manifest = json.loads((WORK / "paket" / "manifest.json").read_text(encoding="utf-8"))
    try:
        done = produce(load(manifest))
    finally:
        comfy_process.stop()
        dump_logs()
    if done:
        emit(done)
    return 0


if __name__ == "__main__":
    sys.exit(main())
