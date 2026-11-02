"""Bitmiş uzun videodan dikey (1080x1920) Short'lar keser.

Düzen: yatay görüntü ortada tam genişlikte, arkada aynı görüntünün bulanık hali, üstte başlık, görüntünün altında
kutulu altyazı, son 2,5 sn "tam bölüm kanalda" çağrısı. Altyazılar ve ses bitmiş videodan alınır; kesim noktaları
çekimlerin repliklerinin altyazıdaki ilk satırından bulunur (uygulamanın zaman çizelgesi birleştirmede kayıyor).

Kullanım: .venv\\Scripts\\python.exe scripts\\short_kes.py <istek.json>
istek.json: {"video_id": 9, "klasor": "...", "shorts": [{"cekim": [6, 14], "baslik": "...", "yayin": "29 Ekim 23:00",
             "not": "..."}], "uzun_baslik": "...", "seviye": "A2"}
"""

import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("VS_DATA_DIR", ROOT / "data"))
FFMPEG = str(ROOT / "engines" / "ffmpeg" / "bin" / "ffmpeg.exe") if (ROOT / "engines" / "ffmpeg").exists() else "ffmpeg"
LEAD, TAIL = 0.25, 0.5  # app/media.py: replikten önce/sonra sahne payı
W, H, FG_H = 1080, 1920, 608
FG_Y = (H - FG_H) // 2
CTA = "FULL STORY ON THE CHANNEL!"


def words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", (s or "").lower().replace("’", "'"))


def seconds(s: str) -> float:
    h, m, x = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(x)


def stamp(t: float) -> str:
    t = max(t, 0)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def subtitle_events(ass: Path) -> list[tuple[float, float, str]]:
    out = []
    for line in ass.read_text(encoding="utf-8").splitlines():
        if line.startswith("Dialogue:"):
            p = line.split(",", 9)
            if p[3] == "Default":
                out.append((seconds(p[1]), seconds(p[2]), p[9]))
    return out


def scene_times(lines: list[str], events: list) -> tuple[dict, dict]:
    """Çekim no -> (ilk altyazı başı, son altyazı sonu). Replik kelimeleri altyazı satırlarına sırayla dağıtılır."""
    i, first, last = 0, {}, {}
    for n, line in enumerate(lines, start=1):
        need = len(words(line))
        if not need:
            continue
        got, first[n] = 0, events[i][0]
        while got < need and i < len(events):
            got += len(words(events[i][2]))
            last[n] = events[i][1]
            i += 1
        if got != need:
            raise SystemExit(f"Altyazı eşleşmedi: çekim {n} ({line!r})")
    return first, last


def span(a: int, b: int, n_scenes: int, first: dict, last: dict) -> tuple[float, float]:
    starts = [k for k in range(a, b + 1) if k in first]
    if not starts:
        raise SystemExit(f"{a}-{b} aralığında konuşan çekim yok")
    start = first[starts[0]] - LEAD
    nxt = next((k for k in range(b + 1, n_scenes + 1) if k in first), None)
    spoken_end = max(last[k] for k in range(a, b + 1) if k in last) + TAIL
    end = min(first[nxt] - LEAD, spoken_end + 1.0) if nxt else spoken_end
    return start, max(end, spoken_end)


def ass_text(text: str) -> str:
    # Yazı tipinde emoji yok; kutuda boş kare çıkmasın.
    text = re.sub(r"[^\w\s.,!?'’…:;\-&]", "", text).strip()
    return text.replace("{", "(").replace("}", ")")


def short_ass(events, start: float, end: float, title: str, level: str) -> str:
    sub_v = H - (FG_Y + FG_H) - 90  # alt hizalı: görüntünün hemen altında
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial Rounded MT Bold,78,&H00FFFFFF,&H00FFFFFF,&H00E81F7B,&H00E81F7B,-1,0,0,0,100,100,0,0,3,18,0,2,60,60,{sub_v - 140},1
Style: Title,Arial Rounded MT Bold,72,&H001FD2FF,&H001FD2FF,&H003D0B1A,&H003D0B1A,-1,0,0,0,100,100,0,0,1,6,0,8,70,70,{FG_Y - 330},1
Style: Badge,Arial Rounded MT Bold,46,&H00E81F7B,&H00E81F7B,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,0,0,3,14,0,8,60,60,{FG_Y - 430},1
Style: Cta,Arial Rounded MT Bold,64,&H00FFFFFF,&H00FFFFFF,&H001721E6,&H001721E6,-1,0,0,0,100,100,0,0,3,18,0,2,60,60,{sub_v - 330},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    length = end - start
    body = [
        f"Dialogue: 0,{stamp(0)},{stamp(length)},Badge,,0,0,0,,{level} LEVEL",
        f"Dialogue: 0,{stamp(0)},{stamp(length)},Title,,0,0,0,,{ass_text(title)}",
        f"Dialogue: 0,{stamp(length - 2.5)},{stamp(length)},Cta,,0,0,0,,{CTA}",
    ]
    for s, e, text in events:
        if e > start and s < end:
            body.append(f"Dialogue: 0,{stamp(s - start)},{stamp(min(e, end) - start)},Default,,0,0,0,,{text}")
    return head + "\n".join(body) + "\n"


def render(video_dir: Path, start: float, end: float, ass: Path, out: Path) -> None:
    length = end - start
    # Kartlar (açılış, Sıra sende...) final.mp4'te araya girer; altyazı zamanları kartsız videoya göre.
    sound = video_dir / "final_kartsiz.mp4"
    if not sound.exists():
        sound = video_dir / "final.mp4"
    graph = (
        f"[0:v]split=2[a][b];"
        f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,eq=brightness=-0.12[bg];"
        f"[b]scale={W}:{FG_H}:flags=lanczos,unsharp=5:5:0.6[fg];"
        f"[bg][fg]overlay=0:{FG_Y},ass={ass.name},format=yuv420p[v];"
        f"[1:a]afade=t=in:d=0.3,afade=t=out:st={max(length - 0.6, 0):.3f}:d=0.6[aout]"
    )
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
           "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(video_dir / "goruntu.mp4"),
           "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(sound),
           "-filter_complex", graph, "-map", "[v]", "-map", "[aout]", "-r", "24",
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True, cwd=ass.parent)


def safe_name(text: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "", ass_text(text)).strip()[:70]


AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
SAATLER = [(0, "23:00"), (1, "15:00"), (1, "23:00")]  # (yayından kaç gün sonra, saat)


def gun_adi(d) -> str:
    return f"{d.day} {AYLAR[d.month - 1]}"


def scenario_json(text: str) -> dict:
    blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    parts = [json.loads(b) for b in blocks] if blocks else [json.loads(text[text.index("{"): text.rindex("}") + 1])]
    merged = dict(parts[0])
    merged["shorts"] = [s for p in parts for s in p.get("shorts") or []]
    return merged


def publish_date(story: str, calendars: list[Path]) -> str:
    """Takvimde bu bölümün yayın tarihi: önce birebir YouTube başlığı, yoksa başlıkla en çok ortak kelimesi
    olan uzun video (en az 3 anlamlı kelime). Bulunamazsa boş."""
    data = scenario_json(story or "{}")
    title = (data.get("youtube") or {}).get("title") or data.get("title") or ""
    common = {"slow", "english", "story", "a2", "muffin", "easy", "listening", "the", "then", "this", "a", "and"}
    mine = set(words(title)) - common
    best, score = "", 2
    for cal in calendars:
        for item in json.loads(cal.read_text(encoding="utf-8")).get("videolar", []):
            if item.get("baslik") == title:
                return item["tarih"]
            if item.get("tur") != "uzun":
                continue
            n = len(mine & (set(words(item.get("baslik", ""))) - common))
            if n > score:
                best, score = item["tarih"], n
    return best


def auto_spec(db, vid: int, yayin: str) -> dict:
    from datetime import date, timedelta

    story, output, level = db.execute(
        "select v.manual_story, v.output_path, w.english_level from video v join workflow w on w.id = v.workflow_id "
        "where v.id = ?", (vid,)).fetchone()
    yayin = yayin or publish_date(story, sorted((ROOT / "takvimler").glob("*.json")))
    if not yayin:
        raise SystemExit(f"Video {vid} takvimde bulunamadı; --yayin TARIH ile çalıştır.")
    day = date.fromisoformat(yayin)
    shorts = scenario_json(story or "{}").get("shorts") or []
    if len(shorts) < 3:
        raise SystemExit(f"Video {vid} senaryosunda 3 short yok (\"shorts\" alanı). Elle istek dosyasıyla çalıştır.")
    long_title = ""
    for cal in (ROOT / "takvimler").glob("*.json"):
        for item in json.loads(cal.read_text(encoding="utf-8")).get("videolar", []):
            if item.get("tarih") == yayin:
                long_title = item.get("baslik", "")
    folder = Path(output).parent if output else DATA / "shorts"
    out = []
    for sh, (plus, hour) in zip(shorts[:3], SAATLER):
        out.append({"cekim": sh["shots"], "baslik": sh["title"], "not": sh.get("note", ""),
                    "yayin": f"{gun_adi(day + timedelta(days=plus))} {hour}"})
    return {"video_id": vid, "gun": gun_adi(day).upper(), "seviye": level or "A2", "uzun_baslik": long_title,
            "klasor": str(folder / f"{gun_adi(day)} günün 3 short videosu"), "shorts": out}


def main(args: list[str]) -> None:
    db = sqlite3.connect(DATA / "videostudio.db")
    if args and args[0] == "--video":
        spec = auto_spec(db, int(args[1]), args[args.index("--yayin") + 1] if "--yayin" in args else "")
    else:
        spec = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    vid = spec["video_id"]
    video_dir = DATA / "uploads" / "videos" / str(vid) / "final"
    lines = [r[0] or "" for r in db.execute('select line from scene where video_id=? order by "order"', (vid,))]
    events = subtitle_events(video_dir / "altyazi.ass")
    first, last = scene_times(lines, events)
    folder = Path(spec["klasor"])
    folder.mkdir(parents=True, exist_ok=True)
    info = [f"{spec.get('gun', '')} GÜNÜN 3 SHORT VİDEOSU".strip(), f"Uzun video: {spec.get('uzun_baslik', '')}", ""]
    for k, sh in enumerate(spec["shorts"], start=1):
        a, b = sh["cekim"]
        start, end = span(a, b, len(lines), first, last)
        if end - start > 59:
            end = start + 59
        ass = folder / f"_short{k}.ass"
        ass.write_text(short_ass(events, start, end, sh["baslik"], spec.get("seviye", "A2")), encoding="utf-8")
        out = folder / f"{k} - {sh['yayin'].replace(':', '.')} - {safe_name(sh['baslik'])}.mp4"
        render(video_dir, start, end, ass, out)
        ass.unlink()
        print(f"{out.name}  ({end - start:.1f} sn, çekim {a}-{b})")
        info += [
            f"SHORT {k}",
            f"  Yükleme: {sh['yayin']}",
            f"  Dosya: {out.name}",
            f"  Başlık: {sh['baslik']} #shorts",
            f"  Açıklama: {sh.get('not', '')}. Full story on the channel: {spec.get('uzun_baslik', '')}",
            "  Ayarlar: 'Çocuklar için yapılmış' = HAYIR, 'Değiştirilmiş/sentetik içerik' = EVET,",
            "           ilgili video olarak uzun bölümü bağla.",
            "",
        ]
    (folder / "YUKLEME_SAATLERI.txt").write_text("\n".join(info), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
