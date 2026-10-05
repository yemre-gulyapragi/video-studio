"""Dudak senkronu köprüsü (Faz 5). Ses motorunun ortamında sidecar/lips_runner.py toplu iş olarak çalışır.

Gerçekçi ve 3D tarzda MuseTalk 1.5 (3D karakterlerin yüzü insan yüzü düzeninde; yüz bulunamazsa basit
ağız aç-kapaya düşer), anime / özel tarzda sese göre basit ağız aç-kapa.
Yalnızca bir karakterin ekranda konuştuğu sahnelere uygulanır; anlatıcı satırı dış sestir.
"""

from collections.abc import Callable

from app import gpu, media, voice
from app.models import Scene, Workflow

RUNNER = voice.RUNNER.parent / "lips_runner.py"
MODELS = ("musetalk", "musetalk_vae", "musetalk_audio", "face")


def needed(scene: Scene) -> bool:
    return bool(scene.speaker_character_id and scene.line.strip())


def mode_for(wf: Workflow) -> str:
    return "musetalk" if wf.style in ("gercekci", "3d") else "mouth"


def fallback_for(wf: Workflow) -> str:
    """MuseTalk yüz bulamazsa (hayvan karakter) denenecek mod; "" ise klip olduğu gibi kalır."""
    return "mouth" if wf.style == "3d" else ""


def ready() -> bool:
    status = voice.model_status()
    return voice.installed() and RUNNER.exists() and all(status.get(k) for k in MODELS)


def run(items: list[dict], on_result: Callable[[dict], None], should_stop: Callable[[], bool] = lambda: False) -> None:
    """items: id, mode, fallback, video, audio, audio_start, duration, out. Sonuç: ok, skipped, note."""
    if not ready():
        raise voice.VoiceError("Dudak senkronu modelleri kurulu değil. Proje klasöründe scripts\\ses_kur.py çalıştırılmalı.")
    with gpu.use("lips"):
        voice.run_batch("lipsync", {"ffmpeg": media.tool(), "items": items}, on_result, should_stop,
                        runner=RUNNER, label="Dudak motoru")
