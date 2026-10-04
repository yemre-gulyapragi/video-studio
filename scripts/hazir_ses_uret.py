"""Karakterler için hazır örnek sesler üretir (Kokoro, Apache 2.0).

Chatterbox bu örneklerden sesi klonlar ve Türkçe / İngilizce konuşturur.
Kurulum: engines/kokoro/venv içinde kokoro-onnx; model dosyaları engines/kokoro altında.
Çalıştırma: engines\\kokoro\\venv\\Scripts\\python.exe scripts\\hazir_ses_uret.py
"""

from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "engines" / "kokoro"
OUT = ROOT / "data" / "hazir-sesler"

TEXT = (
    "Every morning I walk down to the old harbor and watch the boats come in. "
    "Some days are quiet, some days are full of stories, and honestly, I love them both."
)

VOICES = {
    "af_heart": ("kadin-sicak", "en-us"),
    "af_bella": ("kadin-enerjik", "en-us"),
    "af_nicole": ("kadin-yumusak", "en-us"),
    "af_sky": ("kadin-genc", "en-us"),
    "bf_emma": ("kadin-olgun", "en-gb"),
    "bf_isabella": ("kadin-zarif", "en-gb"),
    "am_michael": ("erkek-sicak", "en-us"),
    "am_fenrir": ("erkek-guclu", "en-us"),
    "am_puck": ("erkek-genc-neseli", "en-us"),
    "am_onyx": ("erkek-kalin-anlatici", "en-us"),
    "bm_george": ("erkek-olgun", "en-gb"),
    "am_santa": ("erkek-yasli-neseli", "en-us"),
}


def main() -> None:
    kokoro = Kokoro(str(ENGINE / "kokoro-v1.0.onnx"), str(ENGINE / "voices-v1.0.bin"))
    OUT.mkdir(parents=True, exist_ok=True)
    for voice, (name, lang) in VOICES.items():
        samples, sr = kokoro.create(TEXT, voice=voice, speed=1.0, lang=lang)
        silence = np.zeros(int(sr * 0.3), dtype=samples.dtype)
        path = OUT / f"{name}.wav"
        sf.write(path, np.concatenate([silence, samples, silence]), sr, subtype="PCM_16")
        print(f"{path.name}: {len(samples) / sr:.1f} sn")


if __name__ == "__main__":
    main()
