"""Çizilen sahne görselinin otomatik denetimi (27 Ekim: köpek iki kez çizildi, Sam yerine rastgele bir adam çıktı).

Görsel, sahnedeki karakterlerin referans görselleriyle birlikte Gemini'ye (OmniRoute önce) gider. Bariz
hata varsa sahne başka tohumla en çok MAX_RETRIES kez yeniden çizilir; yine olmazsa görsel uyarıyla kabul
edilir. Gemini'ye ulaşılamazsa denetim atlanır, üretim durmaz.
"""

import logging
from pathlib import Path

from app import gemini, media
from app.db import DATA_DIR

log = logging.getLogger("videostudio.image_check")

MAX_RETRIES = 2
CHECK_SIDE = 768
TIMEOUT = 90
# Video 9 (29 Ekim): akşam mutfak sahneleri 26-47 parlaklıkta çizildi, video sonuna doğru neredeyse siyahtı;
# aydınlık sahneler ~105. Gemini'ye sormadan kodda ölçülür, Gemini yoksa da yakalanır. 60 fazla katıydı: Etsy'nin
# renkli, karakterleri aydınlık gece sokağı (34) iki kez boşuna yeniden çizildi. Yalnız neredeyse siyah kare döner;
# loş sahneyi görsel istemindeki BRIGHT_LIGHTING düzeltir.
DARK_LIMIT = 30

# "Hata var mı?" diye sorunca iki aynı köpeği kaçırdı (sahne 110); her karakteri tek tek saydırmak gerekiyor.
SYSTEM = """You are a strict quality reviewer for frames of a 3D animated children's cartoon.
The first image is the generated frame. The next images are the reference images of the main characters, in the listed order.
1. figures: scan the frame from left to right and list EVERY person and animal you see as a separate entry, even when
   two look exactly the same (two identical puppies are two entries). position: left, center-left, center, center-right
   or right. what: 3-8 English words. match: the name of the reference character it looks like (same species, fur or
   hair color, clothes), "background" for a small figure in a background crowd, or "none" for a main figure that matches
   no reference (e.g. a beardless man where the reference has a beard and glasses).
2. defects: clear defects a viewer would notice at normal size: extra or missing limbs or fingers, merged bodies, melted
   or distorted faces or eyes, visible text, letters or watermark. Background crowds, small imperfections and pose or
   lighting differences from the reference are fine. Write each defect as a short Turkish sentence; empty if none."""

SCHEMA = {
    "type": "object",
    "properties": {
        "figures": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"position": {"type": "string"}, "what": {"type": "string"}, "match": {"type": "string"}},
                "required": ["position", "what", "match"],
            },
        },
        "defects": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["figures", "defects"],
}


def problems_of(data: dict, names: list[str]) -> list[str]:
    """Gemini'nin listelediği figürlerden Türkçe sorun listesi. Sayım kodda yapılır."""
    matches = [str(f.get("match", "")).strip().lower() for f in data.get("figures") or []]
    out = []
    for name in names:
        count = matches.count(name.lower())
        if count > 1:
            out.append(f"{name} {count} kez çizilmiş.")
        elif count == 0 and data.get("figures") is not None:
            out.append(f"{name} görselde yok.")
    if names and "none" in matches:
        out.append("Görselde referanslara benzemeyen biri var (karakter yerine başka biri çizilmiş olabilir).")
    return out + [str(d).strip() for d in data.get("defects") or [] if str(d).strip()]


def _jpeg(src: Path, name: str) -> bytes:
    tmp = DATA_DIR / "tmp" / f"denetim_{name}.jpg"
    tmp.parent.mkdir(exist_ok=True)
    try:
        media.shrink_image(src, tmp, CHECK_SIDE)
        return tmp.read_bytes()
    finally:
        tmp.unlink(missing_ok=True)


def review(api_key: str, models: list, frame: bytes, refs: list[tuple[str, Path]], prompt: str) -> tuple[bool | None, str]:
    """(geçti mi, Türkçe not). None: denetlenemedi (Gemini/OmniRoute yok, kota, okunamayan görsel)."""
    raw = DATA_DIR / "tmp" / "denetim_kare.png"
    raw.parent.mkdir(exist_ok=True)
    dark: list[str] = []
    try:
        raw.write_bytes(frame)
        level = media.brightness(raw)
        if level is not None and level < DARK_LIMIT:
            dark = ["Görsel çok karanlık."]
        images = [_jpeg(raw, "kare")] + [_jpeg(path, f"ref{i}") for i, (_, path) in enumerate(refs)]
        listed = "\n".join(f"Reference image {i + 1}: {name}" for i, (name, _) in enumerate(refs)) or "No main characters."
        # Doğrudan Gemini önce: OmniRoute üzerinden yan yana iki aynı köpek tek sayıldı ve cevaba önceki
        # isteklerdeki ad ("Muffin") karıştı; doğrudan Gemini ikisini de gördü (27 Ekim). Kota biterse OmniRoute.
        models = [m for m in models if not isinstance(m, gemini.Route)] + [m for m in models if isinstance(m, gemini.Route)]
        data, _ = gemini.generate_json(
            api_key, models, SYSTEM, f"Main characters:\n{listed}\n\nRequested prompt: {prompt}", SCHEMA, TIMEOUT, images
        )
    except Exception as exc:  # denetim üretimi asla durdurmaz
        log.warning("Görsel denetlenemedi: %s", exc)
        return (False, dark[0]) if dark else (None, "Otomatik kontrol yapılamadı")
    finally:
        raw.unlink(missing_ok=True)
    problems = dark + problems_of(data, [name for name, _ in refs])
    return (False, " ".join(problems)) if problems else (True, "")
