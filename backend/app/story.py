"""Hikaye ve senaryo yazımı (Faz 2).

Yapay zeka modunda Gemini konudan senaryo yazar; manuel modda kullanıcının
hikayesini sahnelere böler. Videolar "hikaye_yaziliyor" durumunda sıraya girer,
arka plandaki döngü onları tek tek yazar. Ağ işi olduğu için laptop üretimiyle
aynı anda çalışabilir.
"""

import asyncio
import json
import logging
import math
import re

from sqlmodel import Session, select

from app import gemini, music, options
from app.db import engine
from app.files import delete_file
from app.models import Character, Scene, Video, Workflow, now
from app.routers.settings import read_all
from app.validation import workflow_characters

log = logging.getLogger("videostudio.story")

POLL_SECONDS = 1.0
GAP_SECONDS = 4.0  # ücretsiz katmanın dakika başı sınırına takılmamak için
WORDS_PER_SECOND = {"en": 2.5, "tr": 2.0}
LANGUAGE_NAMES = {"en": "İngilizce", "tr": "Türkçe"}

CONTENT_RULES = {
    "hikaye": "Giriş, gelişme ve sonuç olan bütün bir hikaye. Küçük bir sorun veya merak, çözüm ve sıcak bir kapanış.",
    "anlatim": "Bilgi veren akıcı bir anlatım. Her sahne tek bir fikir veya bilgi taşır; sonda kısa bir özet veya çağrı.",
    "skec": "Kısa komedi skeci. Hızlı diyaloglar, net bir kurulum ve son sahnede bir espri (punchline).",
}

SYSTEM_PROMPT = """Sen kısa sosyal medya videoları ve çocuk animasyonları yazan deneyimli bir senaristsin.
Çıktın doğrudan bir video üretim hattına girer: her sahne yaklaşık {seconds} saniyelik tek bir görsel veya klip ve onun seslendirmesidir.

Kurallar:
- title: videonun başlığı, {lang} dilinde.
- summary: hikayenin 1-2 cümlelik özeti. Video dili ne olursa olsun özet her zaman Türkçe yazılır.
- line: o sahnede söylenen tek replik ya da anlatım, yalnızca {lang} dilinde. {seconds} saniyeyi dolduracak uzunlukta: {min_words}-{words} kelime (daha kısası videoyu seçilen süreden kısa bırakır). Konuşma yoksa speaker "{no_speaker}" ve line boş olur.
- speaker: yalnızca verilen listeden biri.
- description: kameranın gördüğü tek, somut an; Türkçe. Karakterleri yalnızca adıyla an; saç, kıyafet, renk gibi görünüş ayrıntılarını yazma (sabit tarifleri görsele ayrıca eklenir). Ne yaptıklarını, nerede durduklarını ve yüz ifadelerini yaz. Bir sahnede en fazla iki karakter görünsün; görsel modeli üç ve daha fazla karakteri birbirine karıştırıyor.
- setting: ortamın kısa tarifi, Türkçe (ör. "orman açıklığı, gün batımı"). Aynı yerde geçen sahnelerde aynı ifadeyi aynen tekrar et; görsel tutarlılık buna bağlı.
- emotion: sahnenin baskın duygusu, Türkçe, bir iki kelime.
- camera: kısa çekim tarifi, Türkçe (ör. "yakın plan", "geniş plan, yavaş yaklaşma", "sola pan").
{kind_rule}
- İlk sahne izleyiciyi ilk iki saniyede yakalamalı.
- Son sahne net bir kapanış olmalı.
- Sahne sayısı tam olarak istenen kadar olmalı."""

KIND_RULE_MIXED = (
    '- kind: karakter ekranda konuşuyorsa veya belirgin bir hareket varsa "video"; anlatım, manzara, geçiş '
    've durağan anlar "kamera" (kamera hareketli fotoğraf). Sahnelerin yaklaşık yarısı "video" olsun.'
)
KIND_RULE_FULL = '- kind: her sahne "video".'


def scene_count(wf: Workflow) -> int:
    return max(2, math.ceil((wf.duration_sec or 30) / options.SECONDS_PER_SCENE))


def speaker_options(session: Session, wf: Workflow) -> dict[str, int | None]:
    """Gemini'nin seçebileceği konuşmacı adı -> karakter id (anlatıcı ve sessiz için None)."""
    mapping: dict[str, int | None] = {c.name: c.id for c in workflow_characters(session, wf.id) if c.name}
    if wf.narrator_mode == "ayri":
        mapping[options.NARRATOR_LABEL] = None
    mapping[options.NO_SPEAKER_LABEL] = None
    return mapping


def build_schema(speakers: list[str], count: int, scene_mode: str) -> dict:
    kinds = ["video", "kamera"] if scene_mode == "karma" else ["video"]
    text = {"type": "string"}
    scene = {
        "type": "object",
        "properties": {
            "setting": text,
            "description": text,
            "speaker": {"type": "string", "enum": speakers},
            "line": text,
            "emotion": text,
            "camera": text,
            "kind": {"type": "string", "enum": kinds},
        },
        "required": ["setting", "description", "speaker", "line", "emotion", "camera", "kind"],
    }
    return {
        "type": "object",
        "properties": {
            "title": text,
            "summary": text,
            "scenes": {"type": "array", "items": scene, "minItems": count, "maxItems": count},
        },
        "required": ["title", "summary", "scenes"],
    }


def _narrator_text(session: Session, wf: Workflow) -> str:
    if wf.narrator_mode == "ayri":
        return f'Ayrı bir anlatıcı var; anlatım satırlarında speaker "{options.NARRATOR_LABEL}".'
    if wf.narrator_mode == "karakter":
        narrator = session.get(Character, wf.narrator_character_id) if wf.narrator_character_id else None
        name = narrator.name if narrator else "karakterlerden biri"
        return f"Anlatımı {name} kendi ağzından yapar; anlatım satırlarında speaker {name}."
    return "Anlatıcı yok; hikaye yalnızca karakterlerin konuşmaları ve görüntüyle anlatılır."


def _scene_dicts(session: Session, video: Video) -> list[dict]:
    names = {c.id: c.name for c in session.exec(select(Character)).all()}
    result = []
    for s in session.exec(select(Scene).where(Scene.video_id == video.id).order_by(Scene.order)):
        speaker = names.get(s.speaker_character_id) if s.speaker_character_id else None
        result.append(
            {
                "setting": s.setting,
                "description": s.description,
                "speaker": speaker or (options.NARRATOR_LABEL if s.line else options.NO_SPEAKER_LABEL),
                "line": s.line,
                "emotion": s.emotion,
                "camera": s.camera,
                "kind": s.kind,
            }
        )
    return result


def build_request(session: Session, wf: Workflow, video: Video) -> tuple[str, str, dict]:
    count = scene_count(wf)
    lang = LANGUAGE_NAMES.get(wf.language or "", "Türkçe")
    words = int(options.SECONDS_PER_SCENE * WORDS_PER_SECOND.get(wf.language or "", 2.0))
    system = SYSTEM_PROMPT.format(
        seconds=options.SECONDS_PER_SCENE,
        lang=lang,
        words=words,
        min_words=max(3, round(words * 0.6)),
        no_speaker=options.NO_SPEAKER_LABEL,
        kind_rule=KIND_RULE_MIXED if wf.scene_mode == "karma" else KIND_RULE_FULL,
    )
    speakers = list(speaker_options(session, wf))
    platform = options.PLATFORMS.get(wf.platform or "", {})
    style = options.STYLES.get(wf.style or "", "")
    if wf.style == "ozel" and wf.custom_style.strip():
        style = f"{style}: {wf.custom_style.strip()}"

    characters = "\n".join(
        f"- {c.name}: kişilik: {c.personality or '-'}; görünüş: {c.description or '-'}"
        for c in workflow_characters(session, wf.id)
    )
    parts = [
        "# Video",
        f"Platform: {platform.get('label', '-')} ({platform.get('aspect', '-')})",
        f"Süre: {options.DURATIONS.get(wf.duration_sec or 0, '-')} · Sahne sayısı: tam olarak {count}",
        f"Dil: {lang}",
        f"Görsel tarz: {style or '-'}",
        f"İçerik türü: {options.CONTENT_TYPES.get(wf.content_type or '', '-')}. "
        f"{CONTENT_RULES.get(wf.content_type or '', '')}",
        f"Anlatıcı: {_narrator_text(session, wf)}",
        f"Konuşmacı listesi: {', '.join(speakers)}",
        "",
        "# Kanalın genel talimatı",
        wf.general_prompt.strip() or "-",
        "",
        "# Karakterler",
        characters or "-",
        "",
        "# Konu",
        video.topic.strip() or "-",
    ]
    if video.story_mode == "manuel":
        parts += [
            "",
            "# Kullanıcının hikayesi",
            "Bu hikayeyi sahnelere böl. Olay örgüsünü ve replikleri koru; yalnızca süreye sığdırmak için kısalt. "
            f"Replikler {lang} değilse {lang} diline çevir.",
            video.manual_story.strip(),
        ]
    previous = _scene_dicts(session, video)
    if previous:
        parts += ["", "# Önceki versiyon", json.dumps({"title": video.title, "scenes": previous}, ensure_ascii=False)]
        if video.story_note.strip():
            parts += [
                "",
                "# Düzeltme notu",
                video.story_note.strip(),
                "Bu notu uygula; notun değiştirmediği kısımları mümkün olduğunca koru.",
            ]
        else:
            parts += ["", "Önceki versiyondan belirgin biçimde farklı, yeni bir versiyon yaz."]
    return system, "\n".join(parts), build_schema(speakers, count, wf.scene_mode)


def naive_split(session: Session, wf: Workflow, video: Video) -> dict:
    """Anahtar yokken manuel hikayeyi cümlelerden eşit parçalara böler."""
    sentences = [s for s in re.split(r"(?<=[.!?…])\s+", video.manual_story.strip()) if s]
    count = max(1, min(scene_count(wf), len(sentences)))
    size = math.ceil(len(sentences) / count)
    chunks = [" ".join(sentences[i : i + size]) for i in range(0, len(sentences), size)]
    speakers = list(speaker_options(session, wf))
    narrator = (
        options.NARRATOR_LABEL
        if wf.narrator_mode == "ayri"
        else next((s for s in speakers if s != options.NO_SPEAKER_LABEL), options.NO_SPEAKER_LABEL)
    )
    if wf.narrator_mode == "karakter" and wf.narrator_character_id:
        narrator_char = session.get(Character, wf.narrator_character_id)
        narrator = narrator_char.name if narrator_char else narrator
    return {
        "title": video.topic,
        "summary": "Anahtar olmadan cümlelere göre bölündü; görsel tarifleri sen doldur ya da anahtar ekleyip yeniden yazdır.",
        "scenes": [
            {
                "setting": "",
                "description": "",
                "speaker": narrator,
                "line": chunk,
                "emotion": "",
                "camera": "",
                "kind": "video" if wf.scene_mode == "tam" or i % 2 == 0 else "kamera",
            }
            for i, chunk in enumerate(chunks)
        ],
    }


def render_script(session: Session, video: Video) -> str:
    """Onaydan sonra senaryo.txt'ye giden okunur metin."""
    lines = [video.title or video.topic, ""]
    if video.story_summary:
        lines += [video.story_summary, ""]
    for n, s in enumerate(_scene_dicts(session, video), start=1):
        kind = "video" if s["kind"] == "video" else "kamera hareketi"
        lines.append(f"Sahne {n} · {s['setting'] or '-'} · {kind}")
        if s["description"]:
            lines.append(f"Görsel: {s['description']}")
        if s["camera"] or s["emotion"]:
            lines.append(f"Kamera: {s['camera'] or '-'} · Duygu: {s['emotion'] or '-'}")
        if s["line"]:
            lines.append(f'{s["speaker"]}: "{s["line"]}"')
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def limit_video_scenes(scenes: list[dict], speakers: dict[str, int | None]) -> None:
    """Karma modda Gemini'nin seçtiği video sahnelerini en çok yarıya indirir (video sahnesi çok yavaş üretiliyor).

    Önce karakterin konuştuğu sahneler video kalır (dudak senkronu orada), sonra sıradaki diğerleri;
    fazlası kamera hareketine döner. Kullanıcının elle seçtiği türe dokunulmaz (yalnızca Gemini yolu).
    """
    limit = math.ceil(len(scenes) / 2)
    chosen = [i for i, s in enumerate(scenes) if s.get("kind") == "video"]
    if len(chosen) <= limit:
        return

    def talking(i: int) -> bool:
        s = scenes[i]
        return bool(speakers.get(str(s.get("speaker", ""))) and str(s.get("line", "")).strip())

    keep = set(sorted(chosen, key=lambda i: (not talking(i), i))[:limit])
    for i in chosen:
        if i not in keep:
            scenes[i]["kind"] = "kamera"


def replace_scenes(session: Session, video: Video, wf: Workflow, scenes: list[dict], by_name: bool) -> None:
    """Sahneleri baştan yazar. by_name: speaker alanı ad mı (Gemini) yoksa karakter id mi (arayüz)."""
    for old in session.exec(select(Scene).where(Scene.video_id == video.id)):
        delete_file(old.image_path)
        session.delete(old)
    session.flush()
    mapping = speaker_options(session, wf)
    valid_ids = {cid for cid in mapping.values() if cid}
    for i, raw in enumerate(scenes):
        if by_name:
            speaker_id = mapping.get(str(raw.get("speaker", "")))
            silent = raw.get("speaker") == options.NO_SPEAKER_LABEL
        else:
            speaker_id = raw.get("speaker_character_id")
            speaker_id = speaker_id if speaker_id in valid_ids else None
            silent = False
        kind = "video" if wf.scene_mode == "tam" else raw.get("kind")
        session.add(
            Scene(
                video_id=video.id,
                order=i + 1,
                setting=str(raw.get("setting", "")).strip(),
                description=str(raw.get("description", "")).strip(),
                speaker_character_id=speaker_id,
                line="" if silent else str(raw.get("line", "")).strip(),
                emotion=str(raw.get("emotion", "")).strip(),
                camera=str(raw.get("camera", "")).strip(),
                kind=kind if kind in ("video", "kamera") else "kamera",
            )
        )
    session.flush()


def write_story(video_id: int) -> None:
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "hikaye_yaziliyor":
            return
        wf = session.get(Workflow, video.workflow_id)
        settings = read_all(session)
        key = settings["gemini_api_key"]
        models = [settings["gemini_model"], settings["gemini_fallback_model"]]
        offline = video.story_mode == "manuel" and not key
        if offline:
            data, model = naive_split(session, wf, video), "basit bölme"
        else:
            system, prompt, schema = build_request(session, wf, video)

    error = ""
    if not offline:
        try:
            data, model = gemini.generate_json(key, models, system, prompt, schema)
            if not data.get("scenes"):
                raise gemini.GeminiError("Gemini hiç sahne döndürmedi")
        except gemini.GeminiError as exc:
            error = str(exc)
        except Exception as exc:  # durum "yazılıyor"da takılı kalmasın
            log.exception("Hikaye yazımında beklenmeyen hata")
            error = f"Beklenmeyen hata: {exc}"

    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "hikaye_yaziliyor":
            return  # bu sırada silindi veya iptal edildi
        wf = session.get(Workflow, video.workflow_id)
        if error:
            video.status = "hikaye_hatasi"
            video.error = error
        else:
            if wf.scene_mode == "karma":
                limit_video_scenes(data["scenes"], speaker_options(session, wf))
            replace_scenes(session, video, wf, data["scenes"], by_name=True)
            video.title = str(data.get("title", "")).strip() or video.topic
            video.story_summary = str(data.get("summary", "")).strip()
            video.story_model = model
            video.script = render_script(session, video)
            video.status = "hikaye_onayi"
            video.error = ""
        video.updated_at = now()
        session.add(video)
        session.commit()


def tick() -> bool:
    """Gemini sırası: önce hikayeler, sonra müzik tarifleri."""
    with Session(engine) as session:
        video = session.exec(
            select(Video).where(Video.status == "hikaye_yaziliyor").order_by(Video.updated_at)
        ).first()
        video_id = video.id if video else None
    if video_id is None:
        return music.tick()
    try:
        write_story(video_id)
    except Exception as exc:
        log.exception("Hikaye kaydedilemedi")
        with Session(engine) as session:
            video = session.get(Video, video_id)
            if video and video.status == "hikaye_yaziliyor":
                video.status = "hikaye_hatasi"
                video.error = f"Hikaye kaydedilemedi: {exc}"
                session.add(video)
                session.commit()
    return True


async def run_forever() -> None:
    while True:
        worked = False
        try:
            worked = await asyncio.to_thread(tick)
        except Exception:  # döngü asla ölmemeli
            log.exception("Hikaye yazımı başarısız")
        await asyncio.sleep(GAP_SECONDS if worked else POLL_SECONDS)
