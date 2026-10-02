"""RunPod Serverless istemcisi (Faz 6).

Bulut yalnızca kullanıcı bir iş için "Buluta gönder" derse çalışır. Gönderilen video
baştan sona bu işçide biter; hata, süre dolması veya laptopun kapanması işi laptoba taşımaz.
Paket: senaryo, onaylı görseller, karakter sesleri ve LoRA'lar, onaylı müzik, ayarlar.
Sonuç uygulama açıkken indirilip çıktı klasörüne yazılır. Ücret, RunPod'un bildirdiği
çalışma süresinden ve ayarlardaki saatlik fiyattan hesaplanır; aylık uyarı gönderimi durdurmaz.
"""

import base64
import io
import json
import logging
import math
import re
import zipfile
from datetime import datetime
from pathlib import Path

import httpx
from sqlmodel import Session, func, select

from app import options
from app.db import UPLOAD_DIR, engine
from app.models import Character, CharacterImage, Expense, Scene, Video, Worker, Workflow, now
from app.routers.settings import read_all
from app.validation import workflow_characters
from app.worker import AI_NOTICE, slug

log = logging.getLogger("videostudio.cloud")

POLL_SECONDS = 3.0
PACKAGE_LIMIT = 6_500_000  # zip baytı; base64 ile RunPod gövde sınırının altında kalsın
MANIFEST_VERSION = 1
ENDPOINT_RE = re.compile(r"[A-Za-z0-9_-]{4,80}")
RUN_URL = "https://api.runpod.ai/v2/{endpoint}/run"
STATUS_URL = "https://api.runpod.ai/v2/{endpoint}/status/{job}"
CANCEL_URL = "https://api.runpod.ai/v2/{endpoint}/cancel/{job}"


class CloudError(Exception):
    pass


def _num(value: str, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def request(method: str, url: str, key: str, body: dict | None = None, timeout: float = 90) -> dict:
    """RunPod REST. Testler bu fonksiyonu değiştirir."""
    response = httpx.request(
        method,
        url,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json=body,
        timeout=timeout,
    )
    try:
        data = response.json()
    except ValueError:
        data = {}
    if response.status_code >= 400:
        message = data.get("error") if isinstance(data, dict) else None
        raise CloudError(f"RunPod {response.status_code}: {message or response.text[:300]}")
    if isinstance(data, dict) and data.get("error") and "status" not in data:
        err = data["error"]
        raise CloudError(err if isinstance(err, str) else json.dumps(err)[:500])
    return data if isinstance(data, dict) else {}


def estimate(session: Session, laptop_minutes: int) -> tuple[int, float]:
    """Bulut süre ve TL tahmini. Fatura bu tahmine değil, gerçek çalışma süresine yazılır."""
    settings = read_all(session)
    if not laptop_minutes:
        return 0, 0.0
    speedup = max(_num(settings["cloud_speedup"], 6), 1)
    minutes = max(1, math.ceil(laptop_minutes / speedup))
    hourly = _num(settings["runpod_hourly_usd"], 0) * _num(settings["usd_try"], 0)
    return minutes, round(minutes / 60 * hourly, 2)


def bill_tl(session: Session, exec_ms: int) -> float:
    settings = read_all(session)
    hours = max(exec_ms, 0) / 3_600_000
    return round(hours * _num(settings["runpod_hourly_usd"], 0) * _num(settings["usd_try"], 0), 2)


def month_spend(session: Session) -> tuple[float, float, bool]:
    """Bu ayın bulut tutarı, uyarı eşiği ve eşik aşıldı mı. Eşik gönderimi durdurmaz."""
    month_start = now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    spent = session.exec(
        select(func.coalesce(func.sum(Expense.amount_tl), 0.0)).where(Expense.created_at >= month_start)
    ).one()
    threshold = _num(read_all(session)["cloud_warn_tl"], 0)
    spent = float(spent or 0)
    return spent, threshold, threshold > 0 and spent >= threshold


def ensure_runpod_worker(session: Session) -> Worker:
    worker = session.exec(select(Worker).where(Worker.kind == "runpod")).first()
    if not worker:
        worker = Worker(kind="runpod", status="kapali")
        session.add(worker)
        session.commit()
        session.refresh(worker)
    return worker


def refresh_worker(session: Session, busy: bool) -> None:
    settings = read_all(session)
    worker = ensure_runpod_worker(session)
    ready = bool(settings["runpod_api_key"] and settings["runpod_endpoint_id"].strip())
    worker.status = "aktif" if busy else ("bosta" if ready else "kapali")
    worker.last_seen = now()
    session.add(worker)
    session.commit()


def _media(path: str | None) -> Path | None:
    if not path:
        return None
    direct = Path(path)
    if direct.is_file():
        return direct
    rel = UPLOAD_DIR / path
    return rel if rel.is_file() else None


def _put(archive: zipfile.ZipFile, name: str, path: Path | None) -> str:
    if not path:
        return ""
    archive.write(path, name)
    return name


def build_package(session: Session, video: Video) -> bytes:
    """Onaylı işin zip'i. Motor ağırlıkları pakete girmez; onlar uç noktadaki imajdadır."""
    wf = session.get(Workflow, video.workflow_id)
    if not wf:
        raise CloudError("Workflow bulunamadı")
    scenes = list(session.exec(select(Scene).where(Scene.video_id == video.id).order_by(Scene.order)))
    if not scenes:
        raise CloudError("Gönderilecek sahne yok")
    settings = read_all(session)
    names = {c.id: c.name for c in session.exec(select(Character)).all()}
    buf = io.BytesIO()
    scene_rows = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for scene in scenes:
            image = _put(archive, f"images/sahne_{scene.order:02d}{Path(scene.image_path or '').suffix or '.png'}", _media(scene.image_path))
            if not image:
                raise CloudError(f"Sahne {scene.order} görseli bulunamadı")
            speaker = names.get(scene.speaker_character_id, "") if scene.speaker_character_id else ""
            scene_rows.append({
                "order": scene.order,
                "setting": scene.setting,
                "description": scene.description,
                "speaker": speaker,
                "speaker_character_id": scene.speaker_character_id,
                "line": scene.line,
                "emotion": scene.emotion,
                "camera": scene.camera,
                "kind": scene.kind,
                "image_prompt": scene.image_prompt,
                "video_prompt": scene.video_prompt,
                "image": image,
                "seed": scene.image_seed or scene.id,
            })
        characters = []
        for character in workflow_characters(session, wf.id):
            voice = _put(archive, f"voices/{character.id}{Path(character.voice_path or '').suffix or '.wav'}", _media(character.voice_path))
            lora = _put(archive, f"loras/{character.id}{Path(character.lora_path or '').suffix or '.safetensors'}", _media(character.lora_path))
            images = []
            for i, row in enumerate(session.exec(select(CharacterImage).where(CharacterImage.character_id == character.id))):
                saved = _put(archive, f"refs/{character.id}_{i}{Path(row.path).suffix or '.png'}", _media(row.path))
                if saved:
                    images.append(saved)
            characters.append({
                "id": character.id,
                "name": character.name,
                "personality": character.personality,
                "description": character.description,
                "prompt_en": character.prompt_en,
                "voice": voice,
                "lora": lora,
                "images": images,
            })
        narrator = ""
        if wf.narrator_mode == "ayri":
            narrator = _put(archive, f"voices/narrator{Path(wf.narrator_voice_path or '').suffix or '.wav'}", _media(wf.narrator_voice_path))
        music = _put(archive, f"music{Path(video.music_path or '').suffix or '.mp3'}", _media(video.music_path))
        if not music:
            raise CloudError("Onaylı müzik dosyası bulunamadı")
        platform = options.PLATFORMS.get(wf.platform or "", options.PLATFORMS["reels"])
        manifest = {
            "version": MANIFEST_VERSION,
            "video_id": video.id,
            "topic": video.topic,
            "title": video.title,
            "script": video.script,
            "publish_text": video.publish_text,
            "language": wf.language,
            "style": wf.style,
            "custom_style": wf.custom_style,
            "scene_mode": wf.scene_mode,
            "subtitle_style": wf.subtitle_style,
            "content_type": wf.content_type,
            "narrator_mode": wf.narrator_mode,
            "narrator_voice": narrator,
            "general_prompt": wf.general_prompt,
            "platform": {"key": wf.platform, "aspect": platform["aspect"], "resolution": platform["resolution"]},
            "duration_sec": wf.duration_sec,
            "music": music,
            "music_volume": _num(settings["music_volume"], 0.25),
            "voice_exaggeration": _num(settings["voice_exaggeration"], 0.5),
            "image_quality": settings["image_quality"],
            "characters": characters,
            "scenes": scene_rows,
        }
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
    raw = buf.getvalue()
    if len(raw) > PACKAGE_LIMIT:
        raise CloudError(
            f"Paket {len(raw) // 1_000_000} MB; RunPod isteğine sığmıyor (sınır {PACKAGE_LIMIT // 1_000_000} MB). "
            "Sahne sayısı veya müzik dosyası küçültülmeli. İş laptoba alınmadı."
        )
    return raw


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _decode(value) -> bytes:
    if not isinstance(value, str) or not value:
        raise CloudError("RunPod çıktısında dosya eksik")
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, TypeError) as exc:
        raise CloudError("RunPod çıktısındaki dosya okunamadı") from exc


def _text(files: dict, name: str, fallback: str) -> str:
    """Metin çıktılar düz yazıdır; görüntü ve video base64'tür."""
    value = files.get(name)
    return value if isinstance(value, str) else fallback


def output_folder(wf: Workflow, video: Video) -> Path:
    base = Path(wf.output_dir) / slug(wf.name) / f"{datetime.now():%Y-%m-%d}_{slug(video.topic)}"
    folder, n = base, 2
    while folder.exists() and Path(video.output_path or "") != folder:
        folder, n = base.with_name(f"{base.name}-{n}"), n + 1
    return folder


def apply_output(session: Session, video: Video, wf: Workflow, output: dict, exec_ms: int) -> None:
    """İndirilen sonucu çıktı klasörüne yazar, harcamayı kaydeder, işi bitirir."""
    files = output.get("files") if isinstance(output, dict) else None
    if not isinstance(files, dict) or "final.mp4" not in files:
        raise CloudError("RunPod final.mp4 döndürmedi")
    folder = output_folder(wf, video)
    try:
        (folder / "sahneler").mkdir(parents=True, exist_ok=True)
        (folder / "ses").mkdir(exist_ok=True)
        (folder / "final.mp4").write_bytes(_decode(files["final.mp4"]))
        if files.get("kapak.jpg"):
            (folder / "kapak.jpg").write_bytes(_decode(files["kapak.jpg"]))
        (folder / "senaryo.txt").write_text(_text(files, "senaryo.txt", video.script), encoding="utf-8")
        notice = AI_NOTICE.get(wf.language or "tr", AI_NOTICE["tr"])
        publish = _text(files, "baslik_aciklama.txt", video.publish_text or video.title or video.topic).rstrip("\n")
        if notice not in publish:
            publish += f"\n\n{notice}"
        (folder / "baslik_aciklama.txt").write_text(publish + "\n", encoding="utf-8")
        (folder / "altyazi.srt").write_text(_text(files, "altyazi.srt", ""), encoding="utf-8")
        for scene in output.get("scenes") or []:
            if not isinstance(scene, dict):
                continue
            order = int(scene.get("order") or 0)
            if scene.get("clip_b64"):
                (folder / "sahneler" / f"sahne_{order:02d}.mp4").write_bytes(_decode(scene["clip_b64"]))
    except OSError as exc:
        raise CloudError(f"Çıktı klasörüne yazılamadı ({folder}): {exc}") from exc

    amount = bill_tl(session, exec_ms)
    session.add(Expense(video_id=video.id, worker="runpod", seconds=max(exec_ms, 0) // 1000, amount_tl=amount))
    video.output_path = str(folder)
    video.duration_sec = float(output.get("duration_sec") or 0)
    video.cloud_exec_ms = max(exec_ms, 0)
    video.actual_cost_tl = amount
    video.progress = 1.0
    video.stage = "bitti"
    video.status = "tamamlandi"
    video.error = ""
    video.updated_at = now()
    session.add(video)
    session.commit()


def _endpoint(settings: dict) -> str:
    endpoint = settings["runpod_endpoint_id"].strip()
    if not settings["runpod_api_key"] or not ENDPOINT_RE.fullmatch(endpoint):
        raise CloudError("RunPod API anahtarı veya endpoint kimliği eksik ya da geçersiz")
    return endpoint


def _fail(video_id: int, message: str) -> None:
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if video and video.status == "buluta_gonderildi":
            video.status, video.error = "hata", message[:1000]
            video.worker = "runpod"
            video.updated_at = now()
            session.add(video)
            session.commit()


def _mark(video_id: int, stage: str, progress: float) -> None:
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "buluta_gonderildi":
            return
        if video.stage != stage or abs(video.progress - progress) > 0.001:
            video.stage, video.progress = stage, progress
            video.updated_at = now()
            session.add(video)
            session.commit()


def submit(video_id: int) -> None:
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "buluta_gonderildi" or video.cloud_job_id:
            return
        settings = read_all(session)
        package = build_package(session, video)
        endpoint = _endpoint(settings)
        key = settings["runpod_api_key"]
    data = request("POST", RUN_URL.format(endpoint=endpoint), key, {"input": {"package_b64": _b64(package)}})
    job_id = str(data.get("id") or "")
    if not job_id:
        raise CloudError("RunPod iş kimliği döndürmedi")
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "buluta_gonderildi":
            try:
                request("POST", CANCEL_URL.format(endpoint=endpoint, job=job_id), key, {})
            except CloudError:
                log.warning("İptal edilen iş RunPod'da durdurulamadı: %s", job_id)
            return
        video.cloud_job_id = job_id
        video.stage, video.progress = "kuyruk", 0.08
        video.updated_at = now()
        session.add(video)
        session.commit()


def poll(video_id: int) -> None:
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "buluta_gonderildi" or not video.cloud_job_id:
            return
        settings = read_all(session)
        endpoint = _endpoint(settings)
        key = settings["runpod_api_key"]
        job_id = video.cloud_job_id
        wf_id = video.workflow_id
    data = request("GET", STATUS_URL.format(endpoint=endpoint, job=job_id), key, timeout=30)
    status = str(data.get("status") or "")
    if status in ("IN_QUEUE", "IN_PROGRESS"):
        _mark(video_id, "kuyruk" if status == "IN_QUEUE" else "calisiyor", 0.08 if status == "IN_QUEUE" else 0.5)
        return
    if status == "COMPLETED":
        output = data.get("output") or {}
        if isinstance(output, dict) and output.get("error"):
            raise CloudError(str(output["error"])[:1000])
        exec_ms = int(data.get("executionTime") or 0)
        with Session(engine) as session:
            video = session.get(Video, video_id)
            wf = session.get(Workflow, wf_id)
            if not video or video.status != "buluta_gonderildi" or not wf:
                return
            apply_output(session, video, wf, output, exec_ms)
        return
    if status == "CANCELLED":
        raise CloudError("RunPod işi iptal etti. İş laptoba alınmadı.")
    if status == "TIMED_OUT":
        raise CloudError("RunPod süre limiti doldu. İş laptoba alınmadı; aynı işçide tekrar denenebilir.")
    if status == "FAILED":
        err = data.get("error") or (data.get("output") or {}).get("error") or "RunPod işi başarısız"
        raise CloudError(str(err)[:1000])
    raise CloudError(f"RunPod bilinmeyen durum: {status or 'boş'}")


def cancel_remote(video: Video) -> None:
    if not video.cloud_job_id:
        return
    with Session(engine) as session:
        settings = read_all(session)
    endpoint = settings["runpod_endpoint_id"].strip()
    if not settings["runpod_api_key"] or not ENDPOINT_RE.fullmatch(endpoint):
        return
    try:
        request("POST", CANCEL_URL.format(endpoint=endpoint, job=video.cloud_job_id), settings["runpod_api_key"], {})
    except CloudError:
        log.warning("RunPod iptali başarısız: %s", video.cloud_job_id)


def sync(video_id: int) -> None:
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "buluta_gonderildi":
            return
        has_job = bool(video.cloud_job_id)
    try:
        if has_job:
            poll(video_id)
        else:
            submit(video_id)
    except CloudError as exc:
        _fail(video_id, str(exc))
    except Exception as exc:
        log.exception("Bulut işi başarısız")
        _fail(video_id, f"Beklenmeyen hata: {exc}")


def tick() -> bool:
    with Session(engine) as session:
        ids = [
            video.id
            for video in session.exec(select(Video).where(Video.status == "buluta_gonderildi").order_by(Video.updated_at))
        ]
        refresh_worker(session, busy=bool(ids))
    for video_id in ids:
        sync(video_id)
    return bool(ids)


async def run_forever() -> None:
    import asyncio

    while True:
        worked = False
        try:
            worked = await asyncio.to_thread(tick)
        except Exception:
            log.exception("Bulut işçisi adımı başarısız")
        await asyncio.sleep(0 if worked else POLL_SECONDS)
