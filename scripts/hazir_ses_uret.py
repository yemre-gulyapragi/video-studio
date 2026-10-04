"""Karakterler için hazır örnek sesler üretir (Kokoro, Apache 2.0).

Chatterbox bu örneklerden sesi klonlar ve Türkçe / İngilizce konuşturur.
Kokoro'da çocuk ve yaşlı sesi yok; bunlar mevcut seslerden türetilir:
  çocuk  perde ve formantlar birlikte yükseltilir (yeniden örnekleme), küçük ses yolu etkisi verir
  yaşlı  perde biraz düşer, konuşma yavaşlar, hafif titreme (tremolo) eklenir
Kurulum: engines/kokoro/venv içinde kokoro-onnx; model dosyaları engines/kokoro altında.
Çalıştırma: engines\\kokoro\\venv\\Scripts\\python.exe scripts\\hazir_ses_uret.py
"""

from dataclasses import dataclass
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
CHILD_TEXT = (
    "Mom, look! I found a tiny frog in the garden and he is so cute! "
    "Can we keep him, please? I promise I will take care of him every single day."
)
ELDER_TEXT = (
    "When I was young, this whole valley was covered with apple trees. "
    "Sit down, my dear, and let me tell you how everything began, a long, long time ago."
)


@dataclass
class Voice:
    name: str
    voice: str
    lang: str = "en-us"
    text: str = TEXT
    pitch: float = 1.0  # >1 tiz, <1 kalın
    speed: float = 1.0  # sonuçtaki konuşma hızı
    tremolo: float = 0.0  # genlik titremesi derinliği (0-1)


VOICES = [
    Voice("kadin-sicak", "af_heart"),
    Voice("kadin-enerjik", "af_bella"),
    Voice("kadin-yumusak", "af_nicole"),
    Voice("kadin-genc", "af_sky"),
    Voice("kadin-olgun", "bf_emma", "en-gb"),
    Voice("kadin-zarif", "bf_isabella", "en-gb"),
    Voice("erkek-sicak", "am_michael"),
    Voice("erkek-guclu", "am_fenrir"),
    Voice("erkek-genc-neseli", "am_puck"),
    Voice("erkek-kalin-anlatici", "am_onyx"),
    Voice("erkek-olgun", "bm_george", "en-gb"),
    Voice("erkek-yasli-neseli", "am_santa"),
    # Ergenlik öncesi erkek çocuk sesi kızınkine yakındır; erkek sesinden türetilince genç gibi duyulur.
    # Erkek çocuklar bu yüzden daha düz tınılı kadın seslerinden, kızlardan biraz pes türetilir.
    Voice("cocuk-kiz", "af_jessica", text=CHILD_TEXT, pitch=1.32, speed=1.05),
    Voice("cocuk-kiz-neseli", "af_bella", text=CHILD_TEXT, pitch=1.30, speed=1.08),
    Voice("cocuk-kiz-sakin", "af_heart", text=CHILD_TEXT, pitch=1.28, speed=0.98),
    Voice("cocuk-erkek", "af_river", text=CHILD_TEXT, pitch=1.42, speed=1.05),
    Voice("cocuk-erkek-neseli", "af_aoede", text=CHILD_TEXT, pitch=1.40, speed=1.08),
    Voice("yasli-kadin", "bf_emma", "en-gb", ELDER_TEXT, pitch=0.93, speed=0.85, tremolo=0.12),
    Voice("yasli-kadin-sicak", "af_heart", text=ELDER_TEXT, pitch=0.90, speed=0.84, tremolo=0.10),
    Voice("yasli-erkek", "bm_george", "en-gb", ELDER_TEXT, pitch=0.92, speed=0.84, tremolo=0.12),
    Voice("yasli-erkek-bilge", "bm_lewis", "en-gb", ELDER_TEXT, pitch=0.94, speed=0.82, tremolo=0.10),
    Voice("yasli-erkek-anlatici", "am_onyx", text=ELDER_TEXT, pitch=0.96, speed=0.85, tremolo=0.08),
]


def resample(samples: np.ndarray, factor: float) -> np.ndarray:
    """Sesi factor kat hızlı çalar: perde ve formantlar factor kat yükselir, süre kısalır."""
    if factor == 1.0:
        return samples
    positions = np.arange(0, len(samples) - 1, factor)
    return np.interp(positions, np.arange(len(samples)), samples).astype(samples.dtype)


def tremolo(samples: np.ndarray, sr: int, depth: float) -> np.ndarray:
    if not depth:
        return samples
    t = np.arange(len(samples)) / sr
    rate = 5.5 + 0.8 * np.sin(2 * np.pi * 0.3 * t)  # hız biraz dalgalansın, mekanik durmasın
    phase = 2 * np.pi * np.cumsum(rate) / sr
    return (samples * (1 - depth / 2 + depth / 2 * np.sin(phase))).astype(samples.dtype)


def render(kokoro: Kokoro, v: Voice) -> tuple[np.ndarray, int]:
    # Yeniden örnekleme hızı da pitch kat artırır; Kokoro'da ona göre yavaş üretilir.
    samples, sr = kokoro.create(v.text, voice=v.voice, speed=v.speed / v.pitch, lang=v.lang)
    samples = tremolo(resample(samples, v.pitch), sr, v.tremolo)
    peak = np.abs(samples).max() or 1.0
    return (samples * (0.9 / peak)).astype(np.float32), sr


def main() -> None:
    kokoro = Kokoro(str(ENGINE / "kokoro-v1.0.onnx"), str(ENGINE / "voices-v1.0.bin"))
    OUT.mkdir(parents=True, exist_ok=True)
    for v in VOICES:
        samples, sr = render(kokoro, v)
        silence = np.zeros(int(sr * 0.3), dtype=samples.dtype)
        path = OUT / f"{v.name}.wav"
        sf.write(path, np.concatenate([silence, samples, silence]), sr, subtype="PCM_16")
        print(f"{path.name}: {len(samples) / sr:.1f} sn")


if __name__ == "__main__":
    main()
