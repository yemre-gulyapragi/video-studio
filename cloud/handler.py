"""RunPod Serverless giriş noktası (Faz 8).

Laptop `input.package_b64` içinde bir zip gönderir (`manifest.json` + dosyalar). İş türleri:
  video  onaylı storyboard'dan final video. Laptoptaki üretim kodu (app.worker.Job) aynen çalışır.
  lora   karakter görsellerinden SDXL LoRA eğitimi (train_lora.py).

Handler bir üreteçtir. Çıktı `/stream/{job_id}` ile parça parça alınır; RunPod tek yanıtı 10 MB,
akış öğesini 1 MB ile sınırlar. Öğeler:
  {"type": "progress", "stage": "klip", "progress": 0.42}
  {"type": "file", "name": "final.mp4", "part": 0, "parts": 12, "data": "<base64>"}
  {"type": "result", "files": {"final.mp4": {"parts": 12, "size": 8123456}}, "duration_sec": 30.0}
  {"type": "error", "message": "..."}
Hata işi laptoba taşımaz; laptop işi "hata" yapar, kullanıcı aynı işçide tekrar gönderebilir.
"""

import base64
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

MANIFEST_VERSION = 2
CHUNK = 600_000  # ham bayt; base64 ile ~800 KB, akış öğesi sınırının altında
PREFIX = "@@ "
HERE = Path(__file__).resolve().parent
# Sahne görselleri laptopta zaten var; geri gönderilmez.
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


class PackageError(Exception):
    pass


def open_package(job_input: dict | None) -> tuple[dict, zipfile.ZipFile]:
    raw = (job_input or {}).get("package_b64")
    if not raw:
        raise PackageError("Paket yok. İş laptoba alınmadı.")
    try:
        archive = zipfile.ZipFile(io.BytesIO(base64.b64decode(raw)))
        manifest = json.loads(archive.read("manifest.json"))
    except (ValueError, KeyError, zipfile.BadZipFile, json.JSONDecodeError):
        raise PackageError("Paket açılamadı. İş laptoba alınmadı.")
    if manifest.get("version") != MANIFEST_VERSION:
        raise PackageError("Paket sürümü bu imajla uyuşmuyor; imajı güncelle. İş laptoba alınmadı.")
    for name in archive.namelist():
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or "\\" in name:
            raise PackageError("Pakette geçersiz dosya adı. İş laptoba alınmadı.")
    return manifest, archive


def file_items(path: Path, name: str) -> Iterator[dict]:
    parts = max(1, math.ceil(path.stat().st_size / CHUNK))
    with open(path, "rb") as f:
        for part in range(parts):
            data = base64.b64encode(f.read(CHUNK)).decode("ascii")
            yield {"type": "file", "name": name, "part": part, "parts": parts, "data": data}


def stream_files(files: dict[str, Path], meta: dict) -> Iterator[dict]:
    summary = {}
    for name, path in files.items():
        yield from file_items(path, name)
        summary[name] = {"parts": max(1, math.ceil(path.stat().st_size / CHUNK)), "size": path.stat().st_size}
    yield {"type": "result", "files": summary, **meta}


def run_child(args: list[str], env: dict | None = None) -> Iterator[dict]:
    """Alt süreç `@@ {json}` satırları yazar; diğer satırlar RunPod günlüğüne gider."""
    proc = subprocess.Popen(
        args, stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})},
    )
    try:
        for line in proc.stdout:
            if line.startswith(PREFIX):
                yield json.loads(line[len(PREFIX):])
            else:
                print(line, end="", flush=True)
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if proc.returncode:
        yield {"type": "error", "message": f"İşçi süreci beklenmedik şekilde kapandı (kod {proc.returncode})"}


def video_task(work: Path) -> Iterator[dict]:
    done = None
    error = None
    # Hatadan sonra da süreç sonuna kadar okunur; motor günlüklerini kapanırken yazar.
    for msg in run_child([sys.executable, "-u", str(HERE / "video_job.py"), str(work)]):
        if msg.get("type") == "done":
            done = msg
        elif msg.get("type") == "error":
            error = error or msg
        else:
            yield msg
    if error:
        yield error
        return
    if not done:
        yield {"type": "error", "message": "Video üretimi sonuç vermeden bitti"}
        return
    folder = Path(done["folder"])
    files = {
        p.relative_to(folder).as_posix(): p
        for p in sorted(folder.rglob("*"))
        if p.is_file() and not (p.parent.name == "sahneler" and p.suffix.lower() in SKIP_SUFFIXES)
    }
    yield from stream_files(files, {"duration_sec": done.get("duration_sec", 0)})


def lora_task(manifest: dict, work: Path) -> Iterator[dict]:
    comfy = Path(os.environ.get("VS_COMFY_DIR", "/opt/comfy"))
    python = os.environ.get("VS_TRAIN_PYTHON") or os.environ.get("VS_COMFY_PYTHON") or sys.executable
    out = work / "lora.safetensors"
    args = [
        python, "-u", str(HERE / "train_lora.py"),
        "--images", str(work / "paket" / "images"),
        "--caption", str(manifest.get("caption") or manifest.get("trigger") or ""),
        "--out", str(out),
        "--checkpoint", str(comfy / "ComfyUI" / "models" / "checkpoints" / "sd_xl_base_1.0.safetensors"),
        "--config", os.environ.get("VS_SDXL_CONFIG", "/opt/models/sdxl-config"),
    ]
    error = None
    for msg in run_child(args):
        if msg.get("type") == "error":
            error = error or msg
        else:
            yield msg
    if error:
        yield error
        return
    if not out.is_file():
        yield {"type": "error", "message": "LoRA eğitimi dosya üretmeden bitti"}
        return
    yield from stream_files({"lora.safetensors": out}, {"trigger": manifest.get("trigger", "")})


def handler(job: dict) -> Iterator[dict]:
    try:
        manifest, archive = open_package(job.get("input"))
    except PackageError as exc:
        yield {"type": "error", "message": str(exc)}
        return
    work = Path(tempfile.mkdtemp(prefix="vs-", dir=os.environ.get("VS_WORK_DIR")))
    try:
        archive.extractall(work / "paket")
        (work / "paket" / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        task = manifest.get("task") or "video"
        if task == "video":
            yield from video_task(work)
        elif task == "lora":
            yield from lora_task(manifest, work)
        else:
            yield {"type": "error", "message": f"Bilinmeyen iş türü: {task}"}
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    import runpod

    runpod.serverless.start({"handler": handler, "return_aggregate_stream": False})
