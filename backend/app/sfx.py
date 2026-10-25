"""Ses efektleri: hazır senaryodaki "sfx" alanı (ör. "gasp") çekimin başına, konuşmanın altına yerleşir.

Sesler data/sfx altında 24 kHz mono WAV olarak durur (scripts/sfx_indir.py Freesound'dan CC0 sesleri indirir).
sfx.json: ad -> {file, title, author, license, url}. Eksik ses sessizce atlanır, video yine üretilir.
"""

import json
from pathlib import Path

from app.db import DATA_DIR

SFX_DIR = DATA_DIR / "sfx"
MANIFEST = SFX_DIR / "sfx.json"

# Senaristin kullanabileceği adlar (SENARIST_BILGI.md'de aynı liste). Değer: Freesound arama sözcükleri.
NAMES = {
    "laugh": "family laughing together",
    "giggle": "child giggle",
    "gasp": "gasp surprise",
    "cry": "child crying",
    "sigh": "sigh",
    "bark": "small dog bark",
    "whine": "puppy whine",
    "splash": "water splash",
    "applause": "small group applause",
    "cheer": "kids cheering yay",
    "boing": "cartoon boing",
    "whoosh": "cartoon whoosh",
    "pop": "cartoon pop",
    "ding": "idea ding bell",
    "thud": "cartoon thud fall",
    "crash": "dishes crash",
    "slip": "slide whistle down",
    "tada": "ta da fanfare",
    "footsteps": "running footsteps",
    "knock": "door knock",
    "doorbell": "doorbell ding dong",
    "munch": "eating crunch",
    "slurp": "slurp drink",
    "rain": "rain on window",
}
SFX_OFFSET = 0.05  # efekt çekim başlangıcından bu kadar sonra çalar (replik media.LEAD'de başlar)


def normalize(name: str) -> str:
    return str(name or "").strip().lower()


def known(name: str) -> bool:
    return normalize(name) in NAMES


def library() -> dict[str, dict]:
    try:
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def path_for(name: str) -> Path | None:
    entry = library().get(normalize(name))
    if not entry:
        return None
    path = SFX_DIR / entry["file"]
    return path if path.is_file() else None

