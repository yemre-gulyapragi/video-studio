"""Ses motoru (engines/voice/venv içinde çalışır; uygulamanın kodunu import etmez).

Komutlar:
  download          models.json'daki sabit sürümleri engines/voice/models altına indirir (kaldığı yerden devam eder)
  tts <job.json>    replikleri seslendirir; her biri bitince sonucu yazar
  align <job.json>  replik seslerindeki kelime zamanlarını çıkarır (faster-whisper)

Sonuçlar stdout'a "@@ " önekli JSON satırları olarak yazılır; diğer çıktılar günlüktür.
Lisanslar: Chatterbox MIT (çıktıya duyulmayan Perth filigranı ekler), faster-whisper ve Whisper MIT.
"""

import json
import os
import sys
import time
import traceback
import urllib.error
import urllib.request
import wave
from pathlib import Path

MANIFEST = json.loads((Path(__file__).parent / "models.json").read_text(encoding="utf-8"))
MODELS_DIR = Path(os.environ.get("VS_VOICE_MODELS", Path.cwd() / "models"))


def emit(obj: dict) -> None:
    sys.stdout.write("@@ " + json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def model_dir(key: str) -> Path:
    return MODELS_DIR / MANIFEST[key]["dir"]


def fetch(url: str, target: Path, size: int, attempts: int = 30) -> None:
    """Kaldığı yerden devam eden indirme. Yarım dosya .part olarak durur, boyutu tutunca yerine konur."""
    part = target.with_name(target.name + ".part")
    for attempt in range(1, attempts + 1):
        have = part.stat().st_size if part.exists() else 0
        if have == size:
            break
        if have > size:
            part.unlink()
            have = 0
        req = urllib.request.Request(url, headers={"Range": f"bytes={have}-", "User-Agent": "video-studio"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                mode = "ab" if resp.status == 206 else "wb"
                done = have if mode == "ab" else 0
                step, mark = max(size // 20, 1), done
                with part.open(mode) as f:
                    while chunk := resp.read(1 << 20):
                        f.write(chunk)
                        done += len(chunk)
                        if done - mark >= step:
                            mark = done
                            log(f"  {target.name}: %{done * 100 // size} ({done >> 20}/{size >> 20} MB)")
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            log(f"  {target.name}: bağlantı koptu ({exc}), {attempt}. deneme, devam ediliyor")
            time.sleep(min(5 * attempt, 30))
    if not part.exists() or part.stat().st_size != size:
        raise RuntimeError(f"{target.name} indirilemedi")
    part.replace(target)


def cmd_download() -> None:
    for key, spec in MANIFEST.items():
        folder = model_dir(key)
        folder.mkdir(parents=True, exist_ok=True)
        log(f"{spec['repo']} ({spec['license']}) indiriliyor")
        for name, size in spec["files"].items():
            target = folder / name
            if target.exists() and target.stat().st_size == size:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            fetch(f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{name}", target, size)
    log("modeller hazır")


def trim_silence(samples, rate: int, threshold_db: float = -42.0, margin: float = 0.06):
    import numpy as np

    if samples.size == 0:
        return samples
    peak = float(np.max(np.abs(samples))) or 1.0
    frame = int(rate * 0.02)
    usable = samples[: len(samples) // frame * frame]
    if usable.size == 0:
        return samples
    rms = np.sqrt(np.mean(usable.reshape(-1, frame) ** 2, axis=1))
    loud = np.where(20 * np.log10(np.maximum(rms, 1e-9) / peak) > threshold_db)[0]
    if loud.size == 0:
        return samples
    start = max(loud[0] * frame - int(margin * rate), 0)
    end = min((loud[-1] + 1) * frame + int(margin * rate), len(samples))
    return samples[start:end]


def write_pcm16(path: Path, samples, rate: int) -> None:
    import numpy as np

    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    tmp = path.with_suffix(".tmp.wav")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    tmp.replace(path)


def with_memory_retry(load, attempts: int = 4):
    """Windows sayfa dosyasını ihtiyaç anında büyütür; büyüme yetişmezse ilk yükleme 1455 ile düşer."""
    import gc

    for attempt in range(1, attempts + 1):
        try:
            return load()
        except OSError as exc:
            if "1455" not in str(exc) or attempt == attempts:
                raise
            log(f"sanal bellek yetmedi, {attempt}. deneme; Windows'un sayfa dosyasını büyütmesi bekleniyor")
            gc.collect()
            time.sleep(10 * attempt)


def cmd_tts(job: dict) -> None:
    import torch
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = with_memory_retry(lambda: ChatterboxMultilingualTTS.from_local(model_dir("tts"), device))
    builtin = model.conds
    log(f"Chatterbox hazır ({device})")
    language = job["language"]
    prepared: dict[str, object] = {}

    # Aynı sesin replikleri art arda üretilir; ses koşulları her ses için bir kere hazırlanır.
    items = sorted(job["items"], key=lambda i: i.get("voice") or "")
    for item in items:
        try:
            ref = item.get("voice")
            if ref:
                if ref not in prepared:
                    model.prepare_conditionals(ref, exaggeration=item["exaggeration"])
                    prepared[ref] = model.conds
                model.conds = prepared[ref]
            else:
                model.conds = builtin
            torch.manual_seed(int(item.get("seed", 0)))
            wav = model.generate(
                item["text"], language_id=language,
                exaggeration=float(item["exaggeration"]), cfg_weight=float(item["cfg"]),
            )
            samples = trim_silence(wav.squeeze(0).numpy(), model.sr)
            write_pcm16(Path(item["out"]), samples, model.sr)
            emit({"id": item["id"], "ok": True, "duration": round(len(samples) / model.sr, 3)})
        except Exception as exc:  # tek replik hatası diğerlerini durdurmasın
            log(traceback.format_exc())
            emit({"id": item["id"], "ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]})
        finally:
            if device == "cuda":
                torch.cuda.empty_cache()


def load_whisper():
    import torch  # CUDA/cuDNN DLL'lerini yükler; CTranslate2 aynılarını kullanır
    from faster_whisper import WhisperModel

    torch_lib = Path(torch.__file__).parent / "lib"
    if hasattr(os, "add_dll_directory") and torch_lib.is_dir():
        os.add_dll_directory(str(torch_lib))
    if torch.cuda.is_available():
        try:
            return WhisperModel(str(model_dir("whisper")), device="cuda", compute_type="float16"), "cuda"
        except Exception as exc:
            log(f"Whisper ekran kartında açılamadı, işlemciye geçiliyor: {exc}")
    return WhisperModel(str(model_dir("whisper")), device="cpu", compute_type="int8"), "cpu"


def transcribe_words(model, item: dict, language: str) -> list[dict]:
    import librosa

    # faster-whisper'ın PyAV çözücüsü PyAV 19 ile uyumsuz; ses burada 16 kHz diziye çevrilir.
    audio, _ = librosa.load(item["audio"], sr=16000, mono=True)
    # Senaryo metni ipucu olarak verilir; Whisper aynı kelimeleri duymaya yatkın olur.
    segments, _ = model.transcribe(
        audio, language=language, word_timestamps=True, initial_prompt=item["text"] or None,
        beam_size=5, condition_on_previous_text=False, vad_filter=False,
    )
    return [{"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)}
            for seg in segments for w in (seg.words or [])]


def cmd_align(job: dict) -> None:
    from faster_whisper import WhisperModel

    model, device = with_memory_retry(load_whisper)
    log(f"Whisper hazır ({device})")
    language = job["language"]
    for item in job["items"]:
        try:
            try:
                words = transcribe_words(model, item, language)
            except RuntimeError as exc:  # cuDNN/cuBLAS eksikse ilk çözümlemede patlar
                if device != "cuda":
                    raise
                log(f"Whisper ekran kartında çalışmadı, işlemciye geçiliyor: {exc}")
                model, device = WhisperModel(str(model_dir("whisper")), device="cpu", compute_type="int8"), "cpu"
                words = transcribe_words(model, item, language)
            emit({"id": item["id"], "ok": True, "words": words})
        except Exception as exc:
            log(traceback.format_exc())
            emit({"id": item["id"], "ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]})


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if command == "download":
            cmd_download()
        elif command in ("tts", "align"):
            job = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
            (cmd_tts if command == "tts" else cmd_align)(job)
        else:
            raise SystemExit(f"bilinmeyen komut: {command}")
    except Exception as exc:
        log(traceback.format_exc())
        emit({"fatal": f"{type(exc).__name__}: {exc}"[:500]})
        sys.exit(1)
    emit({"done": True})


if __name__ == "__main__":
    main()
