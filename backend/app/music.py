"""Müzik tarifi ve kütüphane önerisi (storyboard onayından sonra).

Gemini tek çağrıda müziği tarif eder (duygu, tempo, tür, değişim anları), etiketli
kütüphaneden bir parça seçer ve paylaşım metnini (başlık, açıklama, etiketler) yazar.
Anahtar yoksa veya Gemini yanıt vermezse sahne duygularından yerel bir tarif ve
etiket eşleşmesiyle öneri yapılır. Müzik üretilmez; kullanıcı öneriyi onaylar veya dosya atar.
"""

import json
import logging

from sqlmodel import Session, select

from app import gemini, options
from app.db import engine
from app.models import MusicTrack, Scene, Video, Workflow, now
from app.routers.settings import read_all

log = logging.getLogger("videostudio.music")

SYSTEM = """Sen kısa videolar için müzik danışmanısın. Videonun hikayesine bakıp arka plan müziğini tarif edersin.
- mood: verilen listeden en uygun duygu. tempo: verilen listeden.
- genre: kısa tür veya enstrüman tarifi, Türkçe (ör. "akustik gitar, ukulele", "orkestral, yaylılar").
- brief: 1-3 cümle Türkçe müzik tarifi: duygu, tempo, tür ve neden.
- changes: müziğin karakterinin değiştiği anlar (saniye ve kısa Türkçe not). Değişim yoksa boş liste.
- track: kütüphaneden en uygun parçanın id'si. Kütüphane boşsa veya hiçbiri uymuyorsa "0".
- reason: parçayı neden seçtiğin, bir cümle Türkçe.
- publish: video dilinde paylaşım metni. title en fazla 70 karakter; description 1-3 cümle; hashtags 5-10 adet, # olmadan.
- publish.learn: öğrenme videosuysa izleyicinin bu videoda öğreneceği 6-10 madde (kelime grupları, kalıplar, konuşma becerileri), video dilinde, her biri kısa; değilse boş liste.
- publish.thumbnail: kapak görselinde büyük yazacak en fazla 5 kelimelik çarpıcı ifade, video dilinde, büyük harfle (ör. "MAYA'S BIRTHDAY GOES WRONG!")."""

MOOD_HINTS = {
    "neseli": ("neşe", "sevin", "mutlu", "coşku", "eğlen"),
    "sakin": ("sakin", "huzur", "dingin", "rahat"),
    "duygusal": ("duygu", "dokunaklı", "sıcak", "şefkat"),
    "heyecanli": ("heyecan", "macera", "merak"),
    "gerilimli": ("gerilim", "korku", "endişe", "tehlike", "panik"),
    "gizemli": ("gizem", "esrarengiz", "tuhaf"),
    "epik": ("destansı", "zafer", "kahraman", "epik"),
    "komik": ("komik", "şaşkın", "espri", "gülünç"),
    "romantik": ("romantik", "aşk", "sevgi"),
    "huzunlu": ("hüzün", "üzgün", "keder", "yalnız"),
}


def library(session: Session) -> list[MusicTrack]:
    return list(session.exec(select(MusicTrack).order_by(MusicTrack.id)))


def score(track: MusicTrack, mood: str, tempo: str, genre: str) -> float:
    s = 2.0 if track.mood == mood else 0.0
    s += 1.0 if track.tempo == tempo else 0.0
    g = set(genre.lower().replace(",", " ").split())
    s += 0.5 * len(g & set(track.genre.lower().replace(",", " ").split()))
    return s


def best_track(tracks: list[MusicTrack], mood: str, tempo: str, genre: str) -> MusicTrack | None:
    if not tracks:
        return None
    return max(tracks, key=lambda t: (score(t, mood, tempo, genre), -t.id))


def local_brief(scenes: list[Scene], wf: Workflow) -> dict:
    counts = {m: 0 for m in options.MUSIC_MOODS}
    for s in scenes:
        e = s.emotion.lower()
        for mood, hints in MOOD_HINTS.items():
            if any(h in e for h in hints):
                counts[mood] += 1
    mood = max(counts, key=counts.get) if any(counts.values()) else (
        "komik" if wf.content_type == "skec" else "sakin" if wf.content_type == "anlatim" else "neseli"
    )
    tempo = "hizli" if mood in ("heyecanli", "komik", "epik") else "yavas" if mood in ("huzunlu", "sakin") else "orta"
    return {
        "mood": mood,
        "tempo": tempo,
        "genre": "",
        "brief": f"{options.MUSIC_MOODS[mood]}, {options.MUSIC_TEMPOS[tempo].lower()} tempolu bir parça "
        "(sahne duygularından çıkarıldı; Gemini'ye ulaşılamadı).",
        "changes": [],
        "reason": "",
        "publish": None,
    }


def _schema(track_ids: list[str]) -> dict:
    text = {"type": "string"}
    return {
        "type": "object",
        "properties": {
            "mood": {"type": "string", "enum": list(options.MUSIC_MOODS)},
            "tempo": {"type": "string", "enum": list(options.MUSIC_TEMPOS)},
            "genre": text,
            "brief": text,
            "changes": {
                "type": "array",
                "items": {"type": "object", "properties": {"at_sec": {"type": "number"}, "note": text}, "required": ["at_sec", "note"]},
            },
            "track": {"type": "string", "enum": track_ids},
            "reason": text,
            "publish": {
                "type": "object",
                "properties": {
                    "title": text, "description": text, "hashtags": {"type": "array", "items": text},
                    "learn": {"type": "array", "items": text}, "thumbnail": text,
                },
                "required": ["title", "description", "hashtags", "learn", "thumbnail"],
            },
        },
        "required": ["mood", "tempo", "genre", "brief", "changes", "track", "reason", "publish"],
    }


def _request(video: Video, wf: Workflow, scenes: list[Scene], tracks: list[MusicTrack]) -> str:
    seconds = options.SECONDS_PER_SHOT if wf.scene_mode == "cekim" else options.SECONDS_PER_SCENE
    payload = {
        "title": video.title or video.topic,
        "summary": video.story_summary,
        "language": options.LANGUAGES.get(wf.language or "", "Türkçe"),
        "duration_sec": wf.duration_sec,
        "content_type": options.CONTENT_TYPES.get(wf.content_type or "", ""),
        "channel": wf.general_prompt,
        "moods": options.MUSIC_MOODS,
        "tempos": options.MUSIC_TEMPOS,
        "scenes": [
            {"n": s.order, "at_sec": round((s.order - 1) * seconds), "setting": s.setting,
             "emotion": s.emotion, "line": s.line}
            for s in scenes
        ],
        "library": [
            {"id": str(t.id), "title": t.title, "mood": t.mood, "tempo": t.tempo, "genre": t.genre,
             "duration_sec": round(t.duration_sec)}
            for t in tracks
        ],
    }
    return json.dumps(payload, ensure_ascii=False)


def publish_text(video: Video, data: dict | None) -> str:
    if not data:
        return f"{video.title or video.topic}\n\n{video.story_summary}\n"
    tags = " ".join(f"#{h.strip().lstrip('#').replace(' ', '')}" for h in data.get("hashtags", []) if h.strip())
    learn = [str(x).strip() for x in data.get("learn") or [] if str(x).strip()]
    learn_block = ("\n\n📚 What you can learn in this video:\n" + "\n".join(f"✅ {x}" for x in learn)) if learn else ""
    return f"{data.get('title', '').strip()}\n\n{data.get('description', '').strip()}{learn_block}\n\n{tags}\n"


def format_brief(data: dict) -> str:
    parts = [data["brief"].strip()]
    if data.get("genre"):
        parts.append(f"Tür: {data['genre'].strip()}")
    for c in data.get("changes", []):
        parts.append(f"{int(c.get('at_sec', 0))}. sn: {str(c.get('note', '')).strip()}")
    return "\n".join(p for p in parts if p)


def write_brief(video_id: int) -> None:
    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status not in options.MUSIC_STATUSES or video.music_brief:
            return
        wf = session.get(Workflow, video.workflow_id)
        scenes = list(session.exec(select(Scene).where(Scene.video_id == video.id).order_by(Scene.order)))
        tracks = library(session)
        settings = read_all(session)
        key, models = gemini.credentials(settings)
        prompt = _request(video, wf, scenes, tracks)
        fallback = local_brief(scenes, wf)

    data = None
    try:
        data, _ = gemini.generate_json(key, models, SYSTEM, prompt, _schema(["0", *(str(t.id) for t in tracks)]))
    except gemini.GeminiError as exc:
        log.warning("Müzik tarifi yazılamadı: %s", exc)

    with Session(engine) as session:
        video = session.get(Video, video_id)
        if not video or video.status not in options.MUSIC_STATUSES or video.music_brief:
            return
        tracks = library(session)
        by_id = {t.id: t for t in tracks}
        info = data if data and data.get("brief") else fallback
        chosen = by_id.get(int(info.get("track") or 0)) if data else None
        chosen = chosen or best_track(tracks, info["mood"], info["tempo"], info.get("genre", ""))
        brief = format_brief(info)
        if chosen and info.get("reason"):
            brief += f"\nÖneri: {chosen.title or 'parça'} – {info['reason'].strip()}"
        video.music_brief = brief
        video.music_tags = json.dumps(
            {k: info.get(k) for k in ("mood", "tempo", "genre", "changes")}, ensure_ascii=False
        )
        video.music_suggested_id = chosen.id if chosen else None
        if not (video.story_mode == "senaryo" and video.publish_text):  # hazır senaryonun YouTube metni korunur
            video.publish_text = publish_text(video, info.get("publish"))
        if not (video.story_mode == "senaryo" and video.thumbnail_text):  # senaryodaki kapak yazısı korunur
            video.thumbnail_text = str((info.get("publish") or {}).get("thumbnail", "")).strip().upper()[:60]
        video.updated_at = now()
        session.add(video)
        session.commit()


def tick() -> bool:
    with Session(engine) as session:
        video = session.exec(
            select(Video)
            .where(Video.status.in_(options.MUSIC_STATUSES), Video.music_brief == "")
            .order_by(Video.updated_at)
        ).first()
        video_id = video.id if video else None
    if video_id is None:
        return False
    try:
        write_brief(video_id)
    except Exception:
        log.exception("Müzik tarifi kaydedilemedi")
        with Session(engine) as session:
            video = session.get(Video, video_id)
            if video and not video.music_brief:
                video.music_brief = "Müzik tarifi yazılamadı. Kütüphaneden bir parça seç veya dosya ata."
                session.add(video)
                session.commit()
    return True
