"""Hazır senaryo içe aktarma: ayrı bir senaristin (Claude) yazdığı JSON, Gemini'ye gitmeden sahnelere dönüşür.

Biçim Masaüstü\\senarist_paketi\\SENARIST_BILGI.md'de: title, summary, teaser, vocabulary, youtube ve
shots (setting, speaker, line, description, motion, emotion, image new|same, shot wide|medium|close).
"""

import json
import re

from app import options

IMAGE = {"new": "yeni", "same": "onceki"}
SHOT = {"wide": "genis", "medium": "orta", "close": "yakin"}
CAMERA = {"wide": "geniş plan", "medium": "orta plan", "close": "yakın plan"}
SILENT = {"none", ""}


class ScenarioError(ValueError):
    pass


def _json_block(text: str) -> dict:
    """Yapıştırılan metinden JSON'u çıkarır (```json bloğu ya da ilk { ile son } arası)."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    elif "{" in text and "}" in text:
        text = text[text.index("{") : text.rindex("}") + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ScenarioError(f"Senaryo geçerli JSON değil ({exc.lineno}. satır, {exc.colno}. sütun): {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ScenarioError("Senaryo bir JSON nesnesi olmalı ({ ... })")
    return data


def _merge_parts(text: str) -> dict:
    """180+ çekimlik bölüm iki JSON bloğu halinde yapıştırılabilir; çekimler art arda eklenir."""
    blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if len(blocks) < 2:
        return _json_block(text)
    parts = [_json_block(b) for b in blocks]
    merged = dict(parts[0])
    merged["shots"] = [s for p in parts for s in p.get("shots") or []]
    return merged


def parse(text: str, speakers: dict[str, int | None]) -> dict:
    """Senaryoyu doğrular ve story.replace_scenes'in beklediği sahne sözlüklerine çevirir.

    speakers: konuşmacı adı -> karakter id (story.speaker_options). Ad büyük/küçük harf duyarsız eşleşir.
    Dönen: title, summary, scenes, teaser (çekim numaraları), publish (baslik_aciklama.txt metni).
    """
    data = _merge_parts(text)
    shots = data.get("shots")
    if not isinstance(shots, list) or not shots:
        raise ScenarioError('Senaryoda "shots" listesi yok ya da boş')
    names = {name.lower(): name for name in speakers if speakers[name]}
    scenes: list[dict] = []
    problems: list[str] = []
    for i, shot in enumerate(shots, start=1):
        if not isinstance(shot, dict):
            problems.append(f"{i}. çekim bir nesne değil")
            continue
        speaker = str(shot.get("speaker", "")).strip()
        line = str(shot.get("line", "")).strip()
        if speaker.lower() in SILENT:
            speaker_name, line = options.NO_SPEAKER_LABEL, ""
        elif speaker.lower() in names:
            speaker_name = names[speaker.lower()]
        else:
            problems.append(f'{i}. çekim: "{speaker}" workflow\'daki karakterler arasında yok')
            continue
        size = str(shot.get("shot", "")).strip().lower()
        motion = str(shot.get("motion", "")).strip()
        scenes.append(
            {
                "setting": str(shot.get("setting", "")).strip(),
                "description": str(shot.get("description", "")).strip(),
                "speaker": speaker_name,
                "line": line,
                "emotion": str(shot.get("emotion", "")).strip(),
                "camera": CAMERA.get(size, ""),
                "kind": "video" if motion else "kamera",
                "image": "yeni" if i == 1 else IMAGE.get(str(shot.get("image", "")).strip().lower(), "yeni"),
                "shot": SHOT.get(size, ""),
                "motion": motion,
            }
        )
    if problems:
        shown = "; ".join(problems[:5]) + (f" (+{len(problems) - 5} hata daha)" if len(problems) > 5 else "")
        raise ScenarioError(f"Senaryoda sorun var: {shown}")
    teaser = sorted({n for n in data.get("teaser") or [] if isinstance(n, int) and 1 < n <= len(scenes)})
    return {
        "title": str(data.get("title", "")).strip(),
        "summary": str(data.get("summary", "")).strip(),
        "scenes": scenes,
        "teaser": teaser,
        "publish": publish_text(data),
    }


def publish_text(data: dict) -> str:
    """YouTube başlık, açıklama, kelime listesi ve etiketler (baslik_aciklama.txt). YouTube bilgisi yoksa boş."""
    yt = data.get("youtube") if isinstance(data.get("youtube"), dict) else {}
    title = str(yt.get("title") or "").strip()
    description = str(yt.get("description") or "").strip()
    if not (title or description):
        return ""
    words = [
        f"✅ {str(v.get('word', '')).strip()} – {str(v.get('example', '')).strip()}".rstrip(" –")
        for v in data.get("vocabulary") or []
        if isinstance(v, dict) and str(v.get("word", "")).strip()
    ]
    tags = [str(t).strip() for t in yt.get("tags") or [] if str(t).strip()]
    text = f"{title or data.get('title', '')}\n\n{description}"
    if words:
        text += "\n\n📚 Words in this video:\n" + "\n".join(words)
    if tags:
        text += "\n\nEtiketler (YouTube Studio'ya): " + ", ".join(tags)
    return text + "\n"
