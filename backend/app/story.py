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

from app import gemini, music, options, scenario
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
    "ingilizce": (
        "İngilizce öğrenenler için yavaş İngilizce aile hikayesi. Günlük hayattan bir olay: küçük bir sorun, "
        "merak ve heyecan, sıcak bir çözüm. Karakterler birbiriyle doğal, günlük konuşma kalıplarıyla konuşur "
        "(selamlaşma, istek, duygu, tarif). Bir kelime teması seç (ör. mutfak, hastane, okul) ve o temanın "
        "kelimelerini hikaye boyunca tekrar tekrar, bağlamıyla kullan. Anlatım yerine diyalog ağırlıklı."
    ),
}
LEVEL_RULES = {
    "A1": "Seviye A1: çok kısa, basit cümleler (en çok 8 kelime), geniş zaman ve şimdiki zaman, en temel kelimeler.",
    "A2": (
        "Seviye A2: kısa ve net cümleler (en çok 12 kelime), basit geçmiş zaman serbest, günlük kelimeler; deyim ve "
        "argo yok; zor bir kelime gerekiyorsa aynı cümlede basitçe açıklanır."
    ),
    "B1": "Seviye B1: doğal ama net cümleler (en çok 16 kelime), yaygın deyimler kullanılabilir.",
}
# Yavaş İngilizcede saniyede söylenen kelime (seslendirme de buna göre yavaşlatılır).
SLOW_WORDS_PER_SECOND = {"A1": 1.5, "A2": 1.8, "B1": 2.1}
PART_SHOTS = 15  # uzun videoda bir çağrıda yazılan çekim; Flash-Lite 16 elemandan uzun zorunlu diziyi reddediyor (400)
SINGLE_CALL_LIMIT = 16  # bundan fazla sahne bölüm bölüm yazılır
TEASER_SHOTS = 3
TEASER_TAG = "LATER IN THIS EPISODE..."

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
SHOT_RULE = (
    '- kind: her çekim "kamera" (görsel üzerinde kamera hareketi).\n'
    '- image: yer, karedeki karakterler veya eylem belirgin biçimde değişiyorsa "yeni" (yeni görsel çizilir); '
    'aynı yerde, aynı karakterlerle konuşma sürüyorsa "onceki" (önceki görsel başka bir kadrajla tekrar kullanılır). '
    'Çekimlerin yaklaşık yarısı "onceki" olsun; aynı görsel en çok 3 çekim art arda kullanılsın. İlk çekim her zaman "yeni".\n'
    '- shot: "genis" (ortamın tamamı), "orta" (karakterler belden yukarı) veya "yakin" (konuşan karakterin yüzü). '
    'Sinema dili kullan: yeni bir yerde önce genis, konuşmada orta ve yakin dönüşümlü; duygusal anlarda yakin.\n'
    "- line: her çekimde tek kısa replik; uzun konuşmayı birden çok çekime böl."
)


def shot_mode(wf: Workflow) -> bool:
    return wf.scene_mode == "cekim"


def seconds_per_scene(wf: Workflow) -> int:
    return options.SECONDS_PER_SHOT if shot_mode(wf) else options.SECONDS_PER_SCENE


def scene_count(wf: Workflow) -> int:
    return max(2, math.ceil((wf.duration_sec or 30) / seconds_per_scene(wf)))


def words_per_second(wf: Workflow) -> float:
    if wf.content_type == "ingilizce":
        return SLOW_WORDS_PER_SECOND.get(wf.english_level, SLOW_WORDS_PER_SECOND["A2"])
    return WORDS_PER_SECOND.get(wf.language or "", 2.0)


def speaker_options(session: Session, wf: Workflow) -> dict[str, int | None]:
    """Gemini'nin seçebileceği konuşmacı adı -> karakter id (anlatıcı ve sessiz için None)."""
    mapping: dict[str, int | None] = {c.name: c.id for c in workflow_characters(session, wf.id) if c.name}
    if wf.narrator_mode == "ayri":
        mapping[options.NARRATOR_LABEL] = None
    mapping[options.NO_SPEAKER_LABEL] = None
    return mapping


def build_schema(speakers: list[str], count: int, scene_mode: str) -> dict:
    kinds = {"karma": ["video", "kamera"], "cekim": ["kamera"]}.get(scene_mode, ["video"])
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
    if scene_mode == "cekim":
        scene["properties"]["image"] = {"type": "string", "enum": ["yeni", "onceki"]}
        scene["properties"]["shot"] = {"type": "string", "enum": ["genis", "orta", "yakin"]}
        scene["required"] += ["image", "shot"]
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


def kind_rule(wf: Workflow) -> str:
    return {"karma": KIND_RULE_MIXED, "cekim": SHOT_RULE}.get(wf.scene_mode, KIND_RULE_FULL)


def system_prompt(wf: Workflow) -> str:
    seconds = seconds_per_scene(wf)
    words = int(seconds * words_per_second(wf))
    return SYSTEM_PROMPT.format(
        seconds=seconds,
        lang=LANGUAGE_NAMES.get(wf.language or "", "Türkçe"),
        words=words,
        min_words=max(3, round(words * 0.6)),
        no_speaker=options.NO_SPEAKER_LABEL,
        kind_rule=kind_rule(wf),
    )


def content_rule(wf: Workflow) -> str:
    rule = CONTENT_RULES.get(wf.content_type or "", "")
    if wf.content_type == "ingilizce":
        rule += " " + LEVEL_RULES.get(wf.english_level, LEVEL_RULES["A2"])
    return rule


def build_request(session: Session, wf: Workflow, video: Video) -> tuple[str, str, dict]:
    count = scene_count(wf)
    lang = LANGUAGE_NAMES.get(wf.language or "", "Türkçe")
    system = system_prompt(wf)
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
        f"İçerik türü: {options.CONTENT_TYPES.get(wf.content_type or '', '-')}. {content_rule(wf)}",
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


def animated_shots(scenes: list[dict], speakers: dict[str, int | None]) -> set[int]:
    """Çekim çekim modunda hareketli (video) üretilecek çekimler: konuşan ya da hareketi yazılı her çekim
    (açılış kancası hariç). Yalnız sessiz ve hareketsiz çekimler kamera hareketi kalır. Eskiden en çok
    yarısıydı; konuşan çekimler durağan fotoğrafa dönüp slayt gösterisi hissi veriyordu (27 Ekim)."""

    def animated(s: dict) -> bool:
        talking = bool(speakers.get(str(s.get("speaker", ""))) and str(s.get("line", "")).strip())
        return talking or bool(str(s.get("motion", "")).strip())

    return {i for i, s in enumerate(scenes) if "teaser_of" not in s and animated(s)}


def image_sources(scenes: list[dict]) -> list[int]:
    """Her çekimin görselini aldığı sahne sırası (0: kendi görseli). "onceki" çekim en yakın kendi görselli
    çekimi kullanır; aynı görsel en çok 3 çekim sürer. "teaser_of" (açılış özeti) gösterdiği çekimin görselini alır."""
    own: list[int] = []  # çekimin gösterdiği görselin üretildiği sıra (1'den)
    result: list[int] = []
    run = 0
    for i, raw in enumerate(scenes):
        after_teaser = i > 0 and "teaser_of" in scenes[i - 1]
        if "teaser_of" not in raw and raw.get("image") == "onceki" and i > 0 and not after_teaser and run < 3:
            own.append(own[-1])
            result.append(own[-1])
            run += 1
        else:
            own.append(i + 1)
            result.append(0)
            run = 1
    for i, raw in enumerate(scenes):
        k = raw.get("teaser_of")
        if isinstance(k, int) and 0 <= k < len(scenes) and "teaser_of" not in scenes[k]:
            result[i] = own[k]
    return result


def remap_image_sources(scenes: list[dict], old_order_to_id: dict[int, int]) -> list[int]:
    """Arayüzden gelen düzenlemede görsel bağlantısı eski sıraya göredir; sahneler taşınmış ya da silinmiş
    olabilir. Bağlantı sahne kimliğiyle yeni sıraya çevrilir; kaynak yoksa veya kendisi başka görsel
    kullanıyorsa çekim kendi görseline döner."""
    new_order = {raw.get("id"): i + 1 for i, raw in enumerate(scenes) if raw.get("id")}
    result = []
    for i, raw in enumerate(scenes):
        src = new_order.get(old_order_to_id.get(int(raw.get("image_from") or 0)))
        result.append(src if src and src != i + 1 else 0)
    return [r if r and not result[r - 1] else 0 for r in result]


def replace_scenes(session: Session, video: Video, wf: Workflow, scenes: list[dict], by_name: bool) -> None:
    """Sahneleri baştan yazar. by_name: speaker alanı ad mı (Gemini) yoksa karakter id mi (arayüz)."""
    old_order_to_id = {s.order: s.id for s in session.exec(select(Scene).where(Scene.video_id == video.id))}
    for old in session.exec(select(Scene).where(Scene.video_id == video.id)):
        delete_file(old.image_path)
        session.delete(old)
    session.flush()
    mapping = speaker_options(session, wf)
    valid_ids = {cid for cid in mapping.values() if cid}
    animated = animated_shots(scenes, mapping) if shot_mode(wf) and by_name else set()
    if not shot_mode(wf):
        image_from = [0] * len(scenes)
    elif by_name:
        image_from = image_sources(scenes)
    else:
        image_from = remap_image_sources(scenes, old_order_to_id)
    for i, raw in enumerate(scenes):
        if by_name:
            speaker_id = mapping.get(str(raw.get("speaker", "")))
            silent = raw.get("speaker") == options.NO_SPEAKER_LABEL
        else:
            speaker_id = raw.get("speaker_character_id")
            speaker_id = speaker_id if speaker_id in valid_ids else None
            silent = False
        kind = {"tam": "video", "cekim": "kamera"}.get(wf.scene_mode, raw.get("kind"))
        if shot_mode(wf):
            kind = ("video" if i in animated else "kamera") if by_name else raw.get("kind")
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
                image_from=image_from[i],
                shot=raw.get("shot") if raw.get("shot") in ("genis", "orta", "yakin") else "",
                tag=str(raw.get("tag", "")).strip()[:60],
                motion=str(raw.get("motion", "")).strip(),
                sfx=str(raw.get("sfx", "")).strip(),
            )
        )
    session.flush()


OUTLINE_SYSTEM = """Sen uzun aile hikayeleri yazan deneyimli bir senaristsin. Şimdi yalnızca bölüm planını yazıyorsun; çekimler sonra bölüm bölüm yazılacak.
- title: videonun başlığı, video dilinde; merak uyandıran kısa bir cümle.
- summary: hikayenin 1-2 cümlelik özeti, Türkçe.
- theme: hikayenin kelime teması (ör. "mutfak ve yemek"), Türkçe.
- parts: istenen sayıda bölüm, sırayla. Her bölüm için summary: o bölümde ne olduğu (2-3 cümle, Türkçe) ve setting: geçtiği yer (Türkçe, aynı yer için aynı ifade).
- Bölümler birlikte giriş, gelişme ve sonucu olan tek bir bütün hikaye oluşturur. İlk bölüm merak uyandırır; ortada bir sorun büyür; son bölüm sıcak bir kapanış ve kısa bir ders içerir."""

TEASER_SYSTEM = """Videonun başına konacak kısa merak kancasını seçiyorsun: hikayenin sonraki bir anından tam olarak 3 çekim, izleyiciyi "ne olacak?" diye merakta bırakacak en heyecanlı ya da duygusal an. Sonucu (çözümü) ele vermeyen bir an seç.
- teaser: seçilen 3 çekimin numarası (n), artan sırada; tercihen art arda.
- after_tag: kancadan sonra asıl hikaye başlarken ekranda yazacak kısa etiket, video dilinde ve büyük harfle (ör. "EARLIER THAT DAY...", "THAT MORNING...")."""


def part_sizes(count: int) -> list[int]:
    parts = math.ceil(count / PART_SHOTS)
    base, extra = divmod(count, parts)
    return [base + (1 if i < extra else 0) for i in range(parts)]


def build_long_plan(session: Session, wf: Workflow, video: Video) -> dict:
    """Uzun video için Gemini'ye gidecek her şey (bölüm planı, bölümler, kanca) tek seferde hazırlanır."""
    system, prompt, _ = build_request(session, wf, video)
    count = scene_count(wf)
    sizes = part_sizes(count)
    prompt = prompt.replace(
        f"Sahne sayısı: tam olarak {count}", f"Toplam çekim sayısı: {count} ({len(sizes)} bölüm halinde yazılır)"
    )
    return {
        "system": system,
        "prompt": prompt,
        "sizes": sizes,
        "speakers": list(speaker_options(session, wf)),
        "scene_mode": wf.scene_mode,
        "teaser": shot_mode(wf),
        "hook": shot_mode(wf) and read_all(session)["opening"] == "true",
    }


def write_long(key: str, models: list, plan: dict) -> tuple[dict, str]:
    """Önce bölüm planı, sonra her bölümün çekimleri, en sonda açılış kancası (çekim çekim modunda)."""
    sizes = plan["sizes"]
    text = {"type": "string"}
    outline_schema = {
        "type": "object",
        "properties": {
            "title": text,
            "summary": text,
            "theme": text,
            "parts": {
                "type": "array",
                "minItems": len(sizes),
                "maxItems": len(sizes),
                "items": {"type": "object", "properties": {"summary": text, "setting": text}, "required": ["summary", "setting"]},
            },
        },
        "required": ["title", "summary", "theme", "parts"],
    }
    outline, model = gemini.generate_json(
        key, models, OUTLINE_SYSTEM, plan["prompt"] + f"\n\n# Görev\nTam olarak {len(sizes)} bölümlük planı yaz.", outline_schema
    )
    parts = outline.get("parts") or []
    scenes: list[dict] = []
    for k, size in enumerate(sizes):
        part = parts[k] if k < len(parts) else {"summary": "", "setting": ""}
        recent = "\n".join(f'{s["speaker"]}: {s["line"]}' for s in scenes[-8:] if s.get("line"))
        prompt = "\n".join(
            [
                plan["prompt"],
                "",
                "# Bölüm planı",
                json.dumps(
                    {"title": outline.get("title", ""), "theme": outline.get("theme", ""), "parts": parts}, ensure_ascii=False
                ),
                "",
                f"# Şimdi yazılacak: bölüm {k + 1}/{len(sizes)}",
                f"{part.get('summary', '')} (yer: {part.get('setting', '')})",
                f"Yalnızca bu bölümü yaz: tam olarak {size} çekim. Önceki bölümün kaldığı yerden devam et; "
                "kapanış yalnızca son bölümde olur.",
                *(["", "# Önceki bölümün son replikleri", recent] if recent else []),
            ]
        )
        data, model = gemini.generate_json(
            key, models, plan["system"], prompt, build_schema(plan["speakers"], size, plan["scene_mode"])
        )
        got = data.get("scenes") or []
        if got and plan["teaser"]:
            got[0]["image"] = "yeni"  # her bölüm yeni bir görselle açılır
        scenes += got
    result = {"title": outline.get("title", ""), "summary": outline.get("summary", ""), "scenes": scenes}
    if plan.get("hook", plan["teaser"]) and len(scenes) >= 20:
        result["scenes"] = add_teaser(key, models, scenes)
    return result, model


def add_teaser(key: str, models: list, scenes: list[dict]) -> list[dict]:
    """Başa sonraki bir andan 3 çekimlik kanca ekler; kancadan sonraki ilk çekime "EARLIER THAT DAY..." yazar.
    Kanca seçilemezse hikaye kancasız kalır (iş durmaz)."""
    listing = "\n".join(
        f'{n}. {s.get("speaker", "")}: {s.get("line", "")} [{s.get("description", "")}]' for n, s in enumerate(scenes, 1)
    )
    schema = {
        "type": "object",
        "properties": {
            "teaser": {"type": "array", "minItems": TEASER_SHOTS, "maxItems": TEASER_SHOTS, "items": {"type": "integer"}},
            "after_tag": {"type": "string"},
        },
        "required": ["teaser", "after_tag"],
    }
    try:
        data, _ = gemini.generate_json(key, models, TEASER_SYSTEM, listing, schema)
    except gemini.GeminiError as exc:
        log.warning("Açılış kancası seçilemedi: %s", exc)
        return scenes
    valid = sorted({n for n in data.get("teaser", []) if isinstance(n, int) and len(scenes) // 3 < n <= len(scenes)})
    return apply_teaser(scenes, valid, str(data.get("after_tag", "")))


def apply_teaser(scenes: list[dict], valid: list[int], after_tag: str = "") -> list[dict]:
    """valid: kancada gösterilecek çekim numaraları (1'den, artan). Boşsa hikaye kancasız kalır."""
    if not valid:
        return scenes
    # Gemini aynı çekimi tekrar verirse kanca yine 3 çekim olsun: seçilen ilk anın devamı eklenir.
    picks = valid[:TEASER_SHOTS]
    n = valid[0]
    while len(picks) < TEASER_SHOTS and n < len(scenes):
        n += 1
        if n not in picks:
            picks.append(n)
    picks.sort()
    # teaser_of: kanca başa eklendikten sonra gösterilen çekimin listedeki yeri (0'dan).
    teaser = [{**scenes[n - 1], "kind": "kamera", "teaser_of": len(picks) + n - 1, "tag": TEASER_TAG} for n in picks]
    body = [dict(s) for s in scenes]
    body[0]["tag"] = after_tag.strip().upper()[:40] or "EARLIER THAT DAY..."
    body[0]["image"] = "yeni"
    return teaser + body


def write_story(video_id: int) -> None:
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status != "hikaye_yaziliyor":
            return
        wf = session.get(Workflow, video.workflow_id)
        settings = read_all(session)
        key, models = gemini.credentials(settings)
        imported = video.story_mode == "senaryo"
        offline = imported or (video.story_mode == "manuel" and not key)
        long = not offline and scene_count(wf) > SINGLE_CALL_LIMIT
        error = ""
        if imported:
            try:
                data, model = import_scenario(session, wf, video), "hazır senaryo"
            except scenario.ScenarioError as exc:
                error = str(exc)
        elif offline:
            data, model = naive_split(session, wf, video), "basit bölme"
        elif long:
            plan = build_long_plan(session, wf, video)
        else:
            system, prompt, schema = build_request(session, wf, video)

    if not offline:
        try:
            if long:
                data, model = write_long(key, models, plan)
            else:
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
            if imported:
                video.publish_text = data.get("publish", "")
                video.thumbnail_text = data.get("thumbnail", "")
            video.status = "hikaye_onayi"
            video.error = ""
        video.updated_at = now()
        session.add(video)
        session.commit()


def import_scenario(session: Session, wf: Workflow, video: Video) -> dict:
    """Yapıştırılan senaryoyu sahnelere çevirir; önerilen kanca varsa (çekim çekim modunda) başa eklenir."""
    data = scenario.parse(video.manual_story, speaker_options(session, wf))
    if shot_mode(wf) and read_all(session)["opening"] == "true" and len(data["teaser"]) >= TEASER_SHOTS:
        data["scenes"] = apply_teaser(data["scenes"], data["teaser"][:TEASER_SHOTS])
    return data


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
