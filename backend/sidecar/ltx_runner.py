"""LTX-2.3 toplu klip üretimi (Wan2GP ortamında çalışır: engines/Wan2GP/.venv).

Kullanım: python ltx_runner.py ltx job.json   (çalışma klasörü Wan2GP kökü)
job.json: {"cli_args": [...], "model_type": "...", "items": [{id, image, audio, prompt, seconds, seed,
           width, height, out}]}
Model bir kez yüklenir, öğeler sırayla üretilir. Her öğenin sonucu bittiği anda "@@ {json}" satırı
olarak yazılır; en sonda "@@ {"done": true}".
"""

import json
import shutil
import sys
import traceback
from pathlib import Path

PREFIX = "@@ "
# Bu hatalardan sonra süreçteki CUDA bağlamı bozulur; sonraki her öğe de anında düşer (28 Ekim, 138. klip).
GPU_FAULTS = ("CUDA error", "CUDA out of memory", "cudaError", "illegal memory access")


def gpu_fault(error: str) -> bool:
    return any(marker in error for marker in GPU_FAULTS)


def emit(msg: dict) -> None:
    print(PREFIX + json.dumps(msg, ensure_ascii=False), flush=True)


def settings_for(item: dict, model_type: str) -> dict:
    s = {
        "model_type": model_type,
        "prompt": item["prompt"],
        "image_prompt_type": "S",
        "image_start": item["image"],
        "resolution": f"{item['width']}x{item['height']}",
        "video_length": f"{item['seconds']:.2f}s",
        "num_inference_steps": 8,
        "seed": int(item["seed"]),
    }
    if item.get("audio"):
        # "A": video, verilen konuşma sesine göre üretilir (ağız sese oturur).
        s.update(audio_prompt_type="A", audio_guide=item["audio"])
    return s


def main() -> None:
    job = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    root = Path.cwd()
    sys.path.insert(0, str(root))
    out_dir = Path(job["tmp_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        from shared.api import init

        session = init(root=root, output_dir=out_dir, cli_args=job["cli_args"], console_output=False)
    except Exception as exc:  # noqa: BLE001 - kurulum hatası tek satırda bildirilir
        emit({"fatal": f"Wan2GP açılamadı: {exc}"})
        traceback.print_exc()
        return
    for item in job["items"]:
        try:
            result = session.submit_task(settings_for(item, job["model_type"])).result()
            files = [Path(f) for f in (result.generated_files or []) if str(f).endswith(".mp4")]
            if not result.success or not files:
                error = "; ".join(e.message for e in result.errors) or "çıktı yok"
            else:
                Path(item["out"]).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(files[-1]), item["out"])
                emit({"id": item["id"], "ok": True})
                continue
        except Exception as exc:  # noqa: BLE001 - bir öğenin hatası diğerlerini durdurmaz
            traceback.print_exc()
            error = str(exc)
        emit({"id": item["id"], "ok": False, "error": error})
        if gpu_fault(error):
            break  # kalanlar yeni süreçte üretilir (app/ltx_gen.py)
    emit({"done": True})


if __name__ == "__main__":
    main()
