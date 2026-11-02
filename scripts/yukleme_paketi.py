"""Bitmiş videonun YouTube yükleme paketi (2 Kasım, SEO): teslim klasörüne YUKLEME_LISTESI.txt ve CEVIRILER.txt.

- Açıklamaya bölüm zamanları (0:00 Intro, mekân değişimleri, sonda tekrar ve test) eklenir; zamanlar bitmiş
  videonun altyazısından bulunur (short_kes.py ile aynı yöntem).
- Başlık ve açıklama 10 dile çevrilir (Gemini; YouTube Studio > Altyazılar > Dil ekle > Başlık ve açıklama).
- Sabitlenecek yorum: oylama + test puanı sorusu.
- Adım adım yükleme listesi (kullanıcı her yüklemede bunu izler).

Video bitince uygulama bunu kendisi çalıştırır. Elle: .venv\\Scripts\\python.exe scripts\\yukleme_paketi.py 14
"""

import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

import short_kes  # noqa: E402

LANGS = ["Spanish", "Portuguese (Brazil)", "Vietnamese", "Indonesian", "Arabic", "Turkish", "Japanese", "Korean",
         "French", "Russian"]
UPLOAD_HOUR = "15:00"
MIN_CHAPTER = 30.0  # YouTube en az 10 sn ister; 30 sn altı mekân geçişi ayrı bölüm olmaz


def stamp(t: float) -> str:
    t = int(max(t, 0))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def place_name(setting: str) -> str:
    name = setting.split(",")[0].strip()
    for prefix in ("cozy ", "big bright ", "small ", "friendly "):
        if name.lower().startswith(prefix):
            name = name[len(prefix):]
    return name[:1].upper() + name[1:]


def chapters(settings: list[str], first: dict, last: dict) -> list[tuple[float, str]]:
    """[(saniye, ad)]: her mekân bloğu bir bölüm, hikayeden sonra tekrar ve test. Konuşmasız çekimin zamanı
    aynı bloktaki ilk konuşmalı çekimden alınır; MIN_CHAPTER'dan kısa bölüm öncekine katılır.
    YouTube kuralı: ilk bölüm 0:00, en az 3 bölüm, her biri en az 10 sn."""
    marks: list[tuple[float, str]] = []
    i = 1
    while i <= len(settings):
        j = i
        while j < len(settings) and settings[j] == settings[i - 1]:
            j += 1  # blok: i..j (1'den sayılır)
        t = next((first[k] for k in range(i, j + 1) if k in first), None)
        if t is not None:
            marks.append((t, place_name(settings[i - 1])))
        i = j + 1
    if last:
        marks.append((max(last.values()) + 1.0, "Replay, Quiz and New Words"))
    clean: list[tuple[float, str]] = []
    for t, name in marks:
        if clean and (t - clean[-1][0] < MIN_CHAPTER or name == clean[-1][1]):
            continue
        clean.append((t, name))
    if not clean:
        return []
    clean[0] = (0.0, clean[0][1] if clean[0][0] < MIN_CHAPTER else "Intro")
    if clean[0][1] == "Intro" and marks and marks[0][0] >= MIN_CHAPTER:
        clean.insert(1, marks[0])
    return clean if len(clean) >= 3 else []


def pinned_comment(data: dict) -> str:
    lines = []
    vote = data.get("vote") or {}
    if vote.get("a") and vote.get("b"):
        lines.append(f"🗳️ {vote.get('question') or 'What should happen next?'}\n"
                     f"A) {vote['a']}\nB) {vote['b']}\nWrite A or B! 👇")
    if data.get("quiz"):
        lines.append("✏️ Quiz time: how many answers did you get right? Write your score (0-3)!")
    lines.append("🔔 New episode every two days. Which word was new for you?")
    return "\n\n".join(lines)


def translate(title: str, description: str) -> list[dict]:
    from sqlmodel import Session

    from app import gemini
    from app.db import engine
    from app.routers.settings import read_all

    with Session(engine) as session:
        key, models = gemini.credentials(read_all(session))
    schema = {"type": "object", "properties": {"translations": {"type": "array", "items": {
        "type": "object", "properties": {"language": {"type": "string"}, "title": {"type": "string"},
                                         "description": {"type": "string"}},
        "required": ["language", "title", "description"]}}}, "required": ["translations"]}
    system = ("You translate YouTube titles and descriptions for an English-learning channel. Keep these exactly in "
              "English: 'Slow English', 'Muffin English', 'A2', character names (Sam, Emma, Max, Ellie, Muffin, Rose), "
              "emojis and hashtags. Titles stay under 100 characters and sound natural and catchy in the target "
              "language; in the title, put the translated hook first and keep 'Slow English' in it.")
    prompt = json.dumps({"languages": LANGS, "title": title, "description": description}, ensure_ascii=False)
    data, _ = gemini.generate_json(key, models, system, prompt, schema, timeout=240)
    return data.get("translations") or []


def calendar_title(story_title: str, yayin: str) -> str:
    for cal in sorted((ROOT / "takvimler").glob("*.json")):
        for item in json.loads(cal.read_text(encoding="utf-8")).get("videolar", []):
            if item.get("tarih") == yayin and item.get("baslik"):
                return item["baslik"]
    return story_title


def main(args: list[str]) -> None:
    vid = int(args[0])
    db = sqlite3.connect(short_kes.DATA / "videostudio.db")
    story, output, publish = db.execute(
        "select manual_story, output_path, publish_text from video where id = ?", (vid,)).fetchone()
    if not output:
        raise SystemExit(f"Video {vid} henüz bitmedi")
    folder = Path(output)
    data = short_kes.scenario_json(story or "{}")
    yayin = args[args.index("--yayin") + 1] if "--yayin" in args else short_kes.publish_date(
        story, sorted((ROOT / "takvimler").glob("*.json")))
    yt = data.get("youtube") or {}
    title = calendar_title(yt.get("title") or data.get("title", ""), yayin) if yayin else yt.get("title", "")

    rows = db.execute('select line, setting from scene where video_id=? order by "order"', (vid,)).fetchall()
    lines, settings = [r[0] or "" for r in rows], [r[1] or "" for r in rows]
    ass = short_kes.DATA / "uploads" / "videos" / str(vid) / "final" / "altyazi.ass"
    marks = []
    if ass.exists():
        first, last = short_kes.scene_times(lines, short_kes.subtitle_events(ass))
        marks = chapters(settings, first, last)

    body = (publish or "").split("\n", 1)[1].strip() if publish and "\n" in publish else (yt.get("description") or "")
    body = body.split("\n\nEtiketler (YouTube Studio'ya):")[0]
    head, _, rest = body.partition("\n\n")
    chapter_text = "\n".join(f"{stamp(t)} {name}" for t, name in marks)
    description = head + (f"\n\n⏱️ Chapters:\n{chapter_text}" if chapter_text else "") + (f"\n\n{rest}" if rest else "")
    description += "\n\nThis video was made with AI."
    tags = ", ".join(yt.get("tags") or [])
    comment = pinned_comment(data)

    day = date.fromisoformat(yayin) if yayin else None
    when = f"{short_kes.gun_adi(day)} {UPLOAD_HOUR}" if day else f"takvimdeki gün {UPLOAD_HOUR}"
    covers = sorted(p.name for p in folder.glob("kapak_[0-9].jpg"))
    steps = f"""YOUTUBE YÜKLEME LİSTESİ — {title}
{'=' * 70}
Yayın: {when} (Zamanla). Klasör: {folder}

1) YouTube Studio > Oluştur > Video yükle > final.mp4
2) BAŞLIK (kopyala):
{title}

3) AÇIKLAMA (kopyala, aşağıdaki iki çizgi arası):
----------------------------------------------------------------------
{description}
----------------------------------------------------------------------

4) KÜÇÜK RESİM: "Test ve karşılaştır" > {', '.join(covers) or 'kapak.jpg'} (üçünü de ekle)
5) OYNATMA LİSTESİ: "Muffin English – Full Series" + konu listesi
6) İZLEYİCİ: "Hayır, çocuklar için yapılmamış"
7) DAHA FAZLA GÖSTER:
   - Değiştirilmiş veya sentetik içerik: EVET
   - Etiketler: {tags}
   - Video dili: İngilizce · Kategori: Eğitim
8) ALTYAZI: Altyazı ekle > Dosya yükle > altyazi.srt (İngilizce)
9) ÇEVİRİLER: Altyazılar > Dil ekle > her dil için "Başlık ve açıklama" > CEVIRILER.txt'den yapıştır
10) BİTİŞ EKRANI: "Video" (en son yüklenen / bir önceki bölüm) + "Abone ol"
11) GÖRÜNÜRLÜK: Zamanla > {when}
12) YAYINDAN SONRA bu yorumu yaz ve SABİTLE:
----------------------------------------------------------------------
{comment}
----------------------------------------------------------------------
13) İlk 24 saat gelen yorumlara cevap ver.
14) Short'lar: "{short_kes.gun_adi(day) if day else ''} günün 3 short videosu" klasöründeki YUKLEME_SAATLERI.txt
    (her Short'ta "İlgili video" = bu bölüm).
"""
    (folder / "YUKLEME_LISTESI.txt").write_text(steps, encoding="utf-8")
    print(f"{folder / 'YUKLEME_LISTESI.txt'} ({len(marks)} bölüm)")

    try:
        tr = translate(title, head + (f"\n\n{rest}" if rest else ""))
    except Exception as exc:  # çeviri olmasa da liste işe yarar
        (folder / "CEVIRILER.txt").write_text(f"Çeviri yapılamadı: {exc}\nTekrar: scripts\\yukleme_paketi.py {vid}\n",
                                               encoding="utf-8")
        print(f"çeviri yapılamadı: {exc}")
        return
    out = ["BAŞLIK VE AÇIKLAMA ÇEVİRİLERİ (YouTube Studio > Altyazılar > Dil ekle > Başlık ve açıklama)", ""]
    for t in tr:
        out += [f"=== {t['language']} ===", "BAŞLIK:", t["title"], "AÇIKLAMA:", t["description"], ""]
    (folder / "CEVIRILER.txt").write_text("\n".join(out), encoding="utf-8")
    print(f"{len(tr)} dil çevrildi")


if __name__ == "__main__":
    main(sys.argv[1:])
