"""Bitmiş bölümleri tek derleme videosunda birleştirir (30 dk / 60 dk derlemeler; GPU gerekmez).

Her bölümün önüne 4 sn başlık kartı ("STORY 2" + bölüm adı) gelir. Çıktı klasöründe final.mp4, kapak.jpg (bölüm
kapaklarından şerit kolaj), baslik_aciklama.txt (YouTube bölümleri = zaman damgaları, kelime listesi, etiketler).

Kullanım: .venv\\Scripts\\python.exe scripts\\derleme.py --tarih 2026-11-05 --video 9 13 14
Başlık takvimler/*.json içinde o tarihteki "derleme" satırından alınır.
"""

import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from short_kes import AYLAR, ass_text, stamp  # noqa: E402

LOCAL = ROOT / "engines" / "ffmpeg" / "bin"
FFMPEG = str(LOCAL / "ffmpeg.exe") if LOCAL.exists() else "ffmpeg"
FFPROBE = str(LOCAL / "ffprobe.exe") if LOCAL.exists() else "ffprobe"
W, H, CARD = 1920, 1080, 4.0
FONT = "Arial Rounded MT Bold"
CARD_SOUND = ROOT / "data" / "sfx" / "ding.wav"


def duration(path: Path) -> float:
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def ass_file(path: Path, w: int, h: int, styles: list[str], events: list[str]) -> None:
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
"""
    body = "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    path.write_text(head + "\n".join(styles) + "\n" + body + "\n".join(events) + "\n", encoding="utf-8")


def episode_cover(ep: dict) -> Path:
    """Yazısız görsel: kapağın ham çizimi, yoksa bölümün ortasından bir sahne (kapakların yazısı kolajda kesilir)."""
    raw = ep["final"] / "kapaklar" / "ham_1.jpg"
    if raw.exists():
        return raw
    scenes = sorted((ep["klasor"] / "sahneler").glob("sahne_*.png"))
    if scenes:
        return scenes[len(scenes) // 3]
    raise SystemExit(f"Video {ep['id']} için görsel yok")


def render_card(ep: dict, k: int, out: Path) -> None:
    """Bulanık bölüm kapağı üstünde 'STORY k' ve bölüm adı; hafif zil sesi, sonra sessizlik."""
    ass = out.with_suffix(".ass")
    ass_file(ass, W, H, [
        f"Style: Num,{FONT},150,&H001FD2FF,&H001FD2FF,&H003D0B1A,&H003D0B1A,-1,0,0,0,100,100,0,0,1,10,0,5,80,80,0,1",
        f"Style: Name,{FONT},92,&H00FFFFFF,&H00FFFFFF,&H00E81F7B,&H00E81F7B,-1,0,0,0,100,100,0,0,3,24,0,2,120,120,260,1",
    ], [
        f"Dialogue: 0,{stamp(0)},{stamp(CARD)},Num,,0,0,0,,{{\\fad(250,250)\\pos({W // 2},{H // 2 - 120})}}STORY {k}",
        f"Dialogue: 0,{stamp(0)},{stamp(CARD)},Name,,0,0,0,,{{\\fad(250,250)}}{ass_text(ep['title'])}",
    ])
    sound = ["-i", str(CARD_SOUND)] if CARD_SOUND.exists() else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    graph = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=18:2,"
             f"eq=brightness=-0.18,ass={ass.name},fade=t=in:d=0.3,fade=t=out:st={CARD - 0.3}:d=0.3,"
             f"fps=24,format=yuv420p,setsar=1[v];"
             f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=0.35,apad,atrim=0:{CARD}[a]")
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-t", str(CARD),
                    "-i", str(episode_cover(ep)), *sound, "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
                    "-t", str(CARD), "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-c:a", "aac",
                    "-b:a", "192k", str(out)], check=True, cwd=out.parent)
    ass.unlink()


def join(parts: list[Path], out: Path) -> None:
    inputs = [x for p in parts for x in ("-i", str(p))]
    norm = "".join(f"[{i}:v]fps=24,format=yuv420p,setsar=1[v{i}];"
                   f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo[a{i}];" for i in range(len(parts)))
    pairs = "".join(f"[v{i}][a{i}]" for i in range(len(parts)))
    graph = f"{norm}{pairs}concat=n={len(parts)}:v=1:a=1[v][a]"
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-stats", "-y", *inputs,
                    "-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "fast",
                    "-crf", "20", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)], check=True)


def collage(eps: list[dict], minutes: int, out: Path) -> None:
    """YouTube kapağı 1280x720: bölüm kapaklarından dikey şeritler + 'N STORIES · M MIN' bandı."""
    n = len(eps[:4])
    sw = 1280 // n
    inputs = [x for ep in eps[:4] for x in ("-i", str(episode_cover(ep)))]
    strips = "".join(f"[{i}:v]scale=-2:720,crop={sw}:720,setsar=1[s{i}];" for i in range(n))
    ass = out.with_name("_kapak.ass")
    ass_file(ass, 1280, 720, [
        f"Style: Band,{FONT},84,&H00FFFFFF,&H00FFFFFF,&H00E81F7B,&H00E81F7B,-1,0,0,0,100,100,0,0,3,22,0,2,40,40,40,1",
        f"Style: Top,{FONT},60,&H001FD2FF,&H001FD2FF,&H003D0B1A,&H003D0B1A,-1,0,0,0,100,100,0,0,1,7,0,8,40,40,30,1",
    ], [
        f"Dialogue: 0,{stamp(0)},{stamp(1)},Top,,0,0,0,,SLOW ENGLISH · A2",
        f"Dialogue: 0,{stamp(0)},{stamp(1)},Band,,0,0,0,,{len(eps)} STORIES · {minutes} MIN",
    ])
    lines = "".join(f"drawbox=x={sw * i - 3}:y=0:w=6:h=720:color=white:t=fill," for i in range(1, n))
    graph = (f"{strips}{''.join(f'[s{i}]' for i in range(n))}hstack=inputs={n},"
             f"pad=1280:720:(ow-iw)/2:0,{lines}ass={ass.name}[v]")
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *inputs, "-filter_complex", graph,
                    "-map", "[v]", "-frames:v", "1", "-q:v", "2", str(out)], check=True, cwd=out.parent)
    ass.unlink()


def hhmmss(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def episode_text(ep: dict) -> tuple[str, list[str], list[str]]:
    """Bölüm başlık dosyasından: kanca paragrafı, kelime satırları, etiketler."""
    f = ep["klasor"] / "baslik_aciklama.txt"
    if not f.exists():
        return "", [], []
    lines = f.read_text(encoding="utf-8").splitlines()
    hook = next((x for x in lines[1:] if x.strip()), "")
    # Eski bölümlerde kelime listesi iki kez yazılmış; kelimeye göre tekille.
    words = list({re.split(r"\s+[–-]\s+", x)[0]: x for x in reversed(lines) if x.startswith("✅")}.values())[::-1]
    tags = next((x.split(":", 1)[1] for x in lines if x.startswith("Etiketler")), "")
    return hook, words, [t.strip() for t in tags.split(",") if t.strip()]


def description(title: str, eps: list[dict], starts: list[float]) -> str:
    out = [title, "", f"{len(eps)} Puddleby family stories in one video. Slow, clear English for A2 learners — "
           "listen, repeat and learn new words with every story.", "", "⏱️ Stories:"]
    out += [f"{hhmmss(s)} Story {k} – {ep['title']}" for k, (ep, s) in enumerate(zip(eps, starts), start=1)]
    words, tags, seen = [], [], set()
    for k, ep in enumerate(eps, start=1):
        hook, w, t = episode_text(ep)
        if hook:
            out += ["", f"📖 Story {k}: {hook}"]
        words += w
        tags += [x for x in t if not (x in seen or seen.add(x))]
    if words:
        out += ["", "📚 Words in this video:", *words]
    base = ["english compilation", "30 minutes english listening", "english stories for learners"]
    out += ["", "#SlowEnglish #EnglishListening #LearnEnglish #A2English #EnglishStories", "",
            f"Etiketler (YouTube Studio'ya): {', '.join(dict.fromkeys(base + tags))}", "",
            "This video was made with AI."]
    return "\n".join(out) + "\n"


def calendar_title(tarih: str) -> str:
    for cal in (ROOT / "takvimler").glob("*.json"):
        for item in json.loads(cal.read_text(encoding="utf-8")).get("videolar", []):
            if item.get("tarih") == tarih and item.get("tur") == "derleme":
                return item["baslik"]
    raise SystemExit(f"Takvimde {tarih} tarihli derleme yok")


def main(args: list[str]) -> None:
    tarih = args[args.index("--tarih") + 1]
    ids = [int(x) for x in args[args.index("--video") + 1:] if x.isdigit()]
    db = sqlite3.connect(ROOT / "data" / "videostudio.db")
    eps = []
    for vid in ids:
        row = db.execute("select title, topic, status, output_path from video where id=?", (vid,)).fetchone()
        if not row or row[2] != "tamamlandi":
            raise SystemExit(f"Video {vid} bitmemiş (durum: {row[2] if row else 'yok'})")
        final = ROOT / "data" / "uploads" / "videos" / str(vid) / "final"
        eps.append({"id": vid, "title": row[0] or row[1], "final": final, "klasor": Path(row[3])})
    title = calendar_title(tarih)
    y, m, d = map(int, tarih.split("-"))
    folder = eps[-1]["klasor"].parent / f"{tarih}_derleme-{len(eps)}-bolum"
    work = folder / "_parcalar"
    work.mkdir(parents=True, exist_ok=True)

    parts, starts, t = [], [], 0.0
    for k, ep in enumerate(eps, start=1):
        card = work / f"kart_{k}.mp4"
        render_card(ep, k, card)
        video = ep["final"] / "final.mp4"
        parts += [card, video]
        starts.append(t)
        t += CARD + duration(video)
        print(f"Story {k}: {ep['title']}  ({hhmmss(starts[-1])})")
    print(f"Toplam {t / 60:.1f} dk, birleştiriliyor...")
    join(parts, folder / "final.mp4")
    minutes = round(t / 60 / 5) * 5
    collage(eps, minutes, folder / "kapak.jpg")
    (folder / "baslik_aciklama.txt").write_text(description(title, eps, starts), encoding="utf-8")
    for p in work.iterdir():
        p.unlink()
    work.rmdir()
    print(f"Hazır: {folder}  (yayın {d} {AYLAR[m - 1]} {y})")


if __name__ == "__main__":
    main(sys.argv[1:])
