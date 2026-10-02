"""RunPod Serverless istemcisi (Faz 6, Faz 8'de akışlı çıktı ve LoRA eğitimi).

Bulut yalnızca kullanıcı bir iş için "Buluta gönder" derse çalışır. Gönderilen video
baştan sona bu işçide biter; hata, süre dolması veya laptopun kapanması işi laptoba taşımaz.
Paket: senaryo, onaylı görseller, video istemleri, karakter sesleri ve referansları, onaylı müzik, ayarlar.
Karakter LoRA'sı da aynı uç noktada, kullanıcı karakter sayfasında "LoRA eğit" derse eğitilir.

Çıktı tek yanıta sığmaz (RunPod /run ve /status 10 MB, akış öğesi 1 MB). Uç nokta dosyaları
parça parça akıtır (`cloud/handler.py`); laptop `/stream` ile çeker ve her parçayı hemen diske
yazar. RunPod sonucu 30 dakika tutar; uygulama o süre içinde açık olmalı. Ücret, RunPod'un bildirdiği
çalışma süresinden ve ayarlardaki saatlik fiyattan hesaplanır; aylık uyarı gönderimi durdurmaz.
"""

import base64
import io
import json
import logging
import math
import re
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

import httpx
from sqlmodel import Session, func, select

from app import media, options, video_gen
from app.db import UPLOAD_DIR, engine
from app.files import delete_file
from app.models import Character, CharacterImage, Expense, Scene, Video, Worker, Workflow, now
from app.routers.settings import read_all
from app.validation import workflow_characters
from app.worker import AI_NOTICE, slug

log = logging.getLogger("videostudio.cloud")

POLL_SECONDS = 3.0
PACKAGE_LIMIT = 6_500_000  # zip baytı; base64 ile RunPod gövde sınırının altında kalsın
MANIFEST_VERSION = 2
ENDPOINT_RE = re.compile(r"[A-Za-z0-9_-]{4,80}")
RUN_URL = "https://api.runpod.ai/v2/{endpoint}/run"
STATUS_URL = "https://api.runpod.ai/v2/{endpoint}/status/{job}"
STREAM_URL = "https://api.runpod.ai/v2/{endpoint}/stream/{job}"
CANCEL_URL = "https://api.runpod.ai/v2/{endpoint}/cancel/{job}"
STAGING = UPLOAD_DIR / "cloud"
REF_SIDE = 512  # dudak senkronunda konuşanı bulmak için yeter
LORA_IMAGE_SIDE = 1280
LORA_MIN_IMAGES = 1
LORA_EST_MINUTES = 20
LORA_TIMEOUT_MS = 60 * 60_000
# İş bittikten sonra eksik parça için bu kadar yoklama beklenir.
COMPLETE_GRACE_POLLS = 5

_incomplete: dict[str, int] = {}
lora_progress: dict[int, float] = {}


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


def _hourly_tl(settings: dict) -> float:
    return _num(settings["runpod_hourly_usd"], 0) * _num(settings["usd_try"], 0)


def estimate(session: Session, laptop_minutes: int) -> tuple[int, float]:
    """Bulut süre ve TL tahmini. Fatura bu tahmine değil, gerçek çalışma süresine yazılır."""
    settings = read_all(session)
    if not laptop_minutes:
        return 0, 0.0
    speedup = max(_num(settings["cloud_speedup"], 6), 1)
    minutes = max(1, math.ceil(laptop_minutes / speedup))
    return minutes, round(minutes / 60 * _hourly_tl(settings), 2)


def lora_estimate(session: Session) -> tuple[int, float]:
    return LORA_EST_MINUTES, round(LORA_EST_MINUTES / 60 * _hourly_tl(read_all(session)), 2)


def bill_tl(session: Session, exec_ms: int) -> float:
    hours = max(exec_ms, 0) / 3_600_000
    return round(hours * _hourly_tl(read_all(session)), 2)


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


def _put_image(archive: zipfile.ZipFile, name: str, path: Path | None, max_side: int) -> str:
    """Görseli küçültüp JPEG koyar; FFmpeg açamazsa olduğu gibi koyar."""
    if not path:
        return ""
    with tempfile.TemporaryDirectory() as tmp:
        small = Path(tmp) / "k.jpg"
        try:
            media.shrink_image(path, small, max_side)
        except media.MediaError:
            return _put(archive, f"{name}{path.suffix or '.png'}", path)
        return _put(archive, f"{name}.jpg", small)


def _check_size(raw: bytes) -> bytes:
    if len(raw) > PACKAGE_LIMIT:
        raise CloudError(
            f"Paket {len(raw) // 1_000_000} MB; RunPod isteğine sığmıyor (sınır {PACKAGE_LIMIT // 1_000_000} MB). "
            "Sahne sayısı, görsel sayısı veya müzik dosyası küçültülmeli. İş laptoba alınmadı."
        )
    return raw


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
        cast = workflow_characters(session, wf.id)
        narrator_character = session.get(Character, wf.narrator_character_id) if wf.narrator_character_id else None
        if narrator_character and narrator_character.id not in {c.id for c in cast}:
            cast.append(narrator_character)
        for character in cast:
            voice = _put(archive, f"voices/{character.id}{Path(character.voice_path or '').suffix or '.wav'}", _media(character.voice_path))
            images = []
            for i, row in enumerate(session.exec(select(CharacterImage).where(CharacterImage.character_id == character.id))):
                saved = _put_image(archive, f"refs/{character.id}_{i}", _media(row.path), REF_SIDE)
                if saved:
                    images.append(saved)
            characters.append({
                "id": character.id,
                "name": character.name,
                "personality": character.personality,
                "description": character.description,
                "prompt_en": character.prompt_en,
                "voice": voice,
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
            "task": "video",
            "video_id": video.id,
            "workflow_name": wf.name,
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
            "narrator_character_id": wf.narrator_character_id,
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
    return _check_size(buf.getvalue())


def lora_trigger(character: Character) -> str:
    return f"vschar{character.id}"


def build_lora_package(session: Session, character: Character) -> bytes:
    rows = list(session.exec(select(CharacterImage).where(CharacterImage.character_id == character.id)))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        images = [
            saved for i, row in enumerate(rows)
            if (saved := _put_image(archive, f"images/{i:02d}", _media(row.path), LORA_IMAGE_SIDE))
        ]
        if len(images) < LORA_MIN_IMAGES:
            raise CloudError("LoRA için karakterin en az bir referans görseli olmalı")
        trigger = character.lora_trigger or lora_trigger(character)
        manifest = {
            "version": MANIFEST_VERSION,
            "task": "lora",
            "character_id": character.id,
            "trigger": trigger,
            # Eğitim yazısı sahne istemindekiyle aynı biçimde: tetik sözcüğü + görünüş etiketi.
            "caption": ", ".join(p for p in (trigger, character.prompt_en.strip()) if p),
            "images": images,
        }
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
    return _check_size(buf.getvalue())


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _endpoint(settings: dict) -> str:
    endpoint = settings["runpod_endpoint_id"].strip()
    if not settings["runpod_api_key"] or not ENDPOINT_RE.fullmatch(endpoint):
        raise CloudError("RunPod API anahtarı veya endpoint kimliği eksik ya da geçersiz")
    return endpoint


def _credentials() -> tuple[str, str]:
    with Session(engine) as session:
        settings = read_all(session)
    return _endpoint(settings), settings["runpod_api_key"]


def _run(package: bytes, timeout_ms: int) -> str:
    endpoint, key = _credentials()
    # Uç noktanın varsayılan süre sınırı (600 sn) video için kısa; sınır iş başına verilir.
    body = {"input": {"package_b64": _b64(package)}, "policy": {"executionTimeout": int(timeout_ms)}}
    data = request("POST", RUN_URL.format(endpoint=endpoint), key, body)
    job_id = str(data.get("id") or "")
    if not job_id:
        raise CloudError("RunPod iş kimliği döndürmedi")
    return job_id


def _cancel(job_id: str) -> None:
    try:
        endpoint, key = _credentials()
        request("POST", CANCEL_URL.format(endpoint=endpoint, job=job_id), key, {})
    except CloudError:
        log.warning("RunPod işi durdurulamadı: %s", job_id)


# --- akışlı çıktı ---------------------------------------------------------


def staging_dir(job_id: str) -> Path:
    return STAGING / re.sub(r"[^A-Za-z0-9_-]", "_", job_id)


def _safe_name(name) -> str | None:
    if not isinstance(name, str) or not name or "\\" in name:
        return None
    path = PurePosixPath(name)
    if path.is_absolute() or any(p in ("", ".", "..") for p in path.parts):
        return None
    return path.as_posix()


def _part_file(folder: Path, name: str, part: int) -> Path:
    return folder / "parts" / f"{name.replace('/', '__')}.{part:05d}"


class StreamState:
    """Bir yoklamada gelen akış öğelerinin özeti."""

    def __init__(self) -> None:
        self.status = ""
        self.progress: tuple[str, float] | None = None
        self.error = ""


def fetch_stream(job_id: str, folder: Path) -> StreamState:
    """Yeni akış öğelerini çeker; dosya parçalarını ve sonuç özetini hemen diske yazar."""
    endpoint, key = _credentials()
    data = request("GET", STREAM_URL.format(endpoint=endpoint, job=job_id), key, timeout=120)
    state = StreamState()
    state.status = str(data.get("status") or "")
    (folder / "parts").mkdir(parents=True, exist_ok=True)
    for entry in data.get("stream") or []:
        item = entry.get("output") if isinstance(entry, dict) else None
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "progress":
            state.progress = (str(item.get("stage") or ""), float(item.get("progress") or 0))
        elif kind == "file":
            name = _safe_name(item.get("name"))
            if not name:
                continue
            try:
                blob = base64.b64decode(item.get("data") or "", validate=True)
            except (ValueError, TypeError) as exc:
                raise CloudError("RunPod çıktısındaki dosya parçası okunamadı") from exc
            _part_file(folder, name, int(item.get("part") or 0)).write_bytes(blob)
        elif kind == "result":
            (folder / "result.json").write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
        elif kind == "error":
            state.error = str(item.get("message") or "RunPod işi başarısız")[:1000]
    if state.status == "FAILED" and not state.error:
        state.error = str(data.get("error") or "RunPod işi başarısız")[:1000]
    return state


def assemble(folder: Path) -> tuple[dict, dict[str, Path]] | None:
    """Sonuç özeti geldiyse ve tüm parçalar indiyse dosyaları birleştirir; eksikse None."""
    result_file = folder / "result.json"
    if not result_file.is_file():
        return None
    result = json.loads(result_file.read_text(encoding="utf-8"))
    files: dict[str, Path] = {}
    for raw_name, info in (result.get("files") or {}).items():
        name = _safe_name(raw_name)
        if not name:
            continue
        parts = [_part_file(folder, name, i) for i in range(int(info.get("parts") or 0))]
        if not all(p.is_file() for p in parts):
            return None
        out = folder / "files" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "wb") as f:
            for p in parts:
                f.write(p.read_bytes())
        if out.stat().st_size != int(info.get("size") or 0):
            raise CloudError(f"RunPod çıktısı eksik indi: {name}")
        files[name] = out
    return result, files


def exec_ms(job_id: str) -> int:
    endpoint, key = _credentials()
    data = request("GET", STATUS_URL.format(endpoint=endpoint, job=job_id), key, timeout=30)
    return int(data.get("executionTime") or 0)


def follow(job_id: str, on_progress) -> tuple[dict, dict[str, Path], int] | None:
    """İşi bir adım izler. Bittiyse (sonuç, dosyalar, çalışma ms), sürüyorsa None; hata CloudError."""
    folder = staging_dir(job_id)
    state = fetch_stream(job_id, folder)
    if state.error:
        raise CloudError(state.error)
    if state.progress:
        on_progress(*state.progress)
    if state.status in ("IN_QUEUE", "IN_PROGRESS", ""):
        return None
    if state.status == "CANCELLED":
        raise CloudError("RunPod işi iptal etti. İş laptoba alınmadı.")
    if state.status == "TIMED_OUT":
        raise CloudError("RunPod süre limiti doldu. İş laptoba alınmadı; aynı işçide tekrar denenebilir.")
    if state.status != "COMPLETED":
        raise CloudError(f"RunPod bilinmeyen durum: {state.status}")
    done = assemble(folder)
    if done is None:
        _incomplete[job_id] = _incomplete.get(job_id, 0) + 1
        if _incomplete[job_id] > COMPLETE_GRACE_POLLS:
            raise CloudError("RunPod işi bitti ama çıktının bir kısmı indirilemedi (sonuç 30 dakika saklanır)")
        return None
    _incomplete.pop(job_id, None)
    return done[0], done[1], exec_ms(job_id)


def drop_staging(job_id: str) -> None:
    _incomplete.pop(job_id, None)
    if job_id:
        shutil.rmtree(staging_dir(job_id), ignore_errors=True)


# --- video ----------------------------------------------------------------


def output_folder(wf: Workflow, video: Video) -> Path:
    base = Path(wf.output_dir) / slug(wf.name) / f"{datetime.now():%Y-%m-%d}_{slug(video.topic)}"
    folder, n = base, 2
    while folder.exists() and Path(video.output_path or "") != folder:
        folder, n = base.with_name(f"{base.name}-{n}"), n + 1
    return folder


def apply_output(session: Session, video: Video, wf: Workflow, result: dict, files: dict[str, Path], exec_ms: int) -> None:
    """İnen dosyaları çıktı klasörüne taşır, harcamayı kaydeder, işi bitirir."""
    if "final.mp4" not in files:
        raise CloudError("RunPod final.mp4 döndürmedi")
    folder = output_folder(wf, video)
    try:
        (folder / "sahneler").mkdir(parents=True, exist_ok=True)
        (folder / "ses").mkdir(exist_ok=True)
        for name, path in files.items():
            dest = folder / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), dest)
        # Sahne görselleri laptopta zaten var; buluttan geri indirilmez.
        for scene in session.exec(select(Scene).where(Scene.video_id == video.id)):
            image = _media(scene.image_path)
            if image:
                shutil.copyfile(image, folder / "sahneler" / f"sahne_{scene.order:02d}{image.suffix}")
        if not (folder / "senaryo.txt").exists():
            (folder / "senaryo.txt").write_text(video.script, encoding="utf-8")
        notice = AI_NOTICE.get(wf.language or "tr", AI_NOTICE["tr"])
        publish_file = folder / "baslik_aciklama.txt"
        publish = (
            publish_file.read_text(encoding="utf-8") if publish_file.exists()
            else video.publish_text or video.title or video.topic
        ).rstrip("\n")
        if notice not in publish:
            publish += f"\n\n{notice}"
        publish_file.write_text(publish + "\n", encoding="utf-8")
    except OSError as exc:
        raise CloudError(f"Çıktı klasörüne yazılamadı ({folder}): {exc}") from exc

    amount = bill_tl(session, exec_ms)
    session.add(Expense(video_id=video.id, worker="runpod", seconds=max(exec_ms, 0) // 1000, amount_tl=amount))
    video.output_path = str(folder)
    video.duration_sec = float(result.get("duration_sec") or 0)
    video.cloud_exec_ms = max(exec_ms, 0)
    video.actual_cost_tl = amount
    video.progress = 1.0
    video.stage = "bitti"
    video.status = "tamamlandi"
    video.error = ""
    video.updated_at = now()
    session.add(video)
    session.commit()


def _fail(video_id: int, message: str) -> None:
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if video and video.status == "buluta_gonderildi":
            video.status, video.error = "hata", message[:1000]
            video.worker = "runpod"
            video.updated_at = now()
            session.add(video)
            session.commit()
            drop_staging(video.cloud_job_id)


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


def video_timeout_ms(video: Video) -> int:
    """Tahminin üç katı, en az 30 dakika, en çok 3 saat; takılan iş saatlerce faturalanmasın."""
    minutes = max(30, 3 * (video.est_minutes or 0))
    return min(minutes, 180) * 60_000


def submit(video_id: int) -> None:
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "buluta_gonderildi" or video.cloud_job_id:
            return
        _endpoint(read_all(session))
    # Video istemleri Gemini ile laptopta yazılır; anahtar buluta gitmez.
    video_gen.write_prompts(video_id)
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "buluta_gonderildi" or video.cloud_job_id:
            return
        package = build_package(session, video)
        timeout = video_timeout_ms(video)
    job_id = _run(package, timeout)
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "buluta_gonderildi":
            _cancel(job_id)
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
        job_id, wf_id = video.cloud_job_id, video.workflow_id

    def on_progress(stage: str, progress: float) -> None:
        _mark(video_id, stage or "calisiyor", round(0.1 + 0.85 * min(max(progress, 0.0), 1.0), 3))

    done = follow(job_id, on_progress)
    if done is None:
        return
    result, files, ms = done
    with Session(engine) as session:
        video = session.get(Video, video_id)
        wf = session.get(Workflow, wf_id)
        if not video or video.status != "buluta_gonderildi" or not wf:
            return
        apply_output(session, video, wf, result, files, ms)
    drop_staging(job_id)


def cancel_remote(video: Video) -> None:
    if not video.cloud_job_id:
        return
    _cancel(video.cloud_job_id)
    drop_staging(video.cloud_job_id)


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


# --- LoRA eğitimi ---------------------------------------------------------


def start_lora(session: Session, character: Character) -> None:
    """Eğitimi kuyruğa alır; gönderimi bulut döngüsü yapar."""
    _endpoint(read_all(session))
    build_lora_package(session, character)  # görsel ve boyut denetimi hemen hata versin
    character.lora_trigger = character.lora_trigger or lora_trigger(character)
    character.lora_status, character.lora_job_id, character.lora_error = "egitiliyor", "", ""
    session.add(character)
    session.commit()


def cancel_lora(session: Session, character: Character) -> None:
    if character.lora_job_id:
        _cancel(character.lora_job_id)
        drop_staging(character.lora_job_id)
    lora_progress.pop(character.id, None)
    character.lora_job_id = ""
    character.lora_status = "hazir" if character.lora_path and (UPLOAD_DIR / character.lora_path).is_file() else ""
    session.add(character)
    session.commit()


def _lora_fail(character_id: int, message: str) -> None:
    lora_progress.pop(character_id, None)
    with Session(engine) as session:
        c = session.get(Character, character_id)
        if c and c.lora_status == "egitiliyor":
            drop_staging(c.lora_job_id)
            c.lora_status, c.lora_error, c.lora_job_id = "hata", message[:1000], ""
            session.add(c)
            session.commit()


def apply_lora(session: Session, character: Character, files: dict[str, Path], ms: int) -> None:
    src = files.get("lora.safetensors")
    if not src:
        raise CloudError("RunPod LoRA dosyası döndürmedi")
    rel = f"characters/{character.id}/lora/lora_{datetime.now():%Y%m%d_%H%M%S}.safetensors"
    dest = UPLOAD_DIR / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), dest)
    old = character.lora_path
    amount = bill_tl(session, ms)
    session.add(Expense(character_id=character.id, worker="runpod", seconds=max(ms, 0) // 1000, amount_tl=amount))
    character.lora_path, character.lora_status, character.lora_error = rel, "hazir", ""
    character.lora_job_id = ""
    character.lora_cost_tl = round((character.lora_cost_tl or 0) + amount, 2)
    session.add(character)
    session.commit()
    if old and old != rel:
        delete_file(old)


def sync_lora(character_id: int) -> None:
    try:
        with Session(engine) as session:
            c = session.get(Character, character_id)
            if not c or c.lora_status != "egitiliyor":
                return
            job_id = c.lora_job_id
            package = None if job_id else build_lora_package(session, c)
        if not job_id:
            job_id = _run(package, LORA_TIMEOUT_MS)
            with Session(engine) as session:
                c = session.get(Character, character_id)
                if not c or c.lora_status != "egitiliyor":
                    _cancel(job_id)
                    return
                c.lora_job_id = job_id
                session.add(c)
                session.commit()
            lora_progress[character_id] = 0.0
            return
        done = follow(job_id, lambda _stage, p: lora_progress.__setitem__(character_id, min(max(p, 0.0), 1.0)))
        if done is None:
            return
        _result, files, ms = done
        with Session(engine) as session:
            c = session.get(Character, character_id)
            if not c or c.lora_status != "egitiliyor" or c.lora_job_id != job_id:
                return
            apply_lora(session, c, files, ms)
        lora_progress.pop(character_id, None)
        drop_staging(job_id)
    except CloudError as exc:
        _lora_fail(character_id, str(exc))
    except Exception as exc:
        log.exception("LoRA eğitimi başarısız")
        _lora_fail(character_id, f"Beklenmeyen hata: {exc}")


# --- döngü ----------------------------------------------------------------


def tick() -> bool:
    with Session(engine) as session:
        ids = [
            video.id
            for video in session.exec(select(Video).where(Video.status == "buluta_gonderildi").order_by(Video.updated_at))
        ]
        loras = [c.id for c in session.exec(select(Character).where(Character.lora_status == "egitiliyor"))]
        refresh_worker(session, busy=bool(ids or loras))
    for video_id in ids:
        sync(video_id)
    for character_id in loras:
        sync_lora(character_id)
    return bool(ids or loras)


async def run_forever() -> None:
    import asyncio

    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            log.exception("Bulut işçisi adımı başarısız")
        await asyncio.sleep(POLL_SECONDS)
