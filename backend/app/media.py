"""FFmpeg işleri: kamera hareketli sahne klibi, ses izi, altyazı gömme ve final birleştirme."""

import array
import json
import shutil
import subprocess
import wave
from dataclasses import dataclass, field
from pathlib import Path

from app import power
from app.db import ROOT_DIR

# Video modelleri 24 fps üretiyor; 30'a çevirmek her 4 karede bir kare tekrarlatıp hareketi takıltıyordu.
FPS = 24
XFADE = 0.4  # sahneler arası geçiş
LEAD = 0.25  # sahne başında replikten önceki sessizlik
TAIL = 0.5  # replikten sonra
SILENT_SCENE = 3.5  # konuşmasız sahne
MIN_SCENE = 2.5
ZOOM_PER_SECOND = 0.02  # kamera hareketi süreye göre: kısa sahnede telaşlı, uzunda durgun olmasın
ZOOM_RANGE = (0.06, 0.14)
VOICE_RATE = 24000

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TR_FOLD = str.maketrans("çğıöşüİI", "cgiosuii")


class MediaError(Exception):
    pass


def tool(name: str = "ffmpeg") -> str | None:
    local = ROOT_DIR / "engines" / "ffmpeg" / "bin" / f"{name}.exe"
    return str(local) if local.exists() else shutil.which(name)


def run(args: list[str], cwd: Path | None = None) -> None:
    exe = tool()
    if not exe:
        raise MediaError("FFmpeg bulunamadı. Proje klasöründe scripts\\ses_kur.py çalıştırılmalı.")
    proc = subprocess.run(
        [exe, "-hide_banner", "-loglevel", "error", "-y", *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=power.creationflags(NO_WINDOW),
    )
    if proc.returncode != 0:
        raise MediaError(f"FFmpeg hatası: {proc.stderr.strip()[-800:]}")


def probe_duration(path: Path) -> float:
    exe = tool("ffprobe")
    if not exe:
        raise MediaError("ffprobe bulunamadı")
    proc = subprocess.run(
        [exe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        creationflags=NO_WINDOW,
    )
    try:
        return float(json.loads(proc.stdout)["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError):
        raise MediaError(f"Ses dosyası okunamadı: {path.name}")


@dataclass
class Slot:
    start: float  # sahnenin final videodaki başlangıcı
    length: float  # sahneye ayrılan süre
    clip: float  # klip uzunluğu: sonraki sahneyle geçiş kadar fazlası var


def timeline(audio_durations: list[float | None], scene_min: float = 0.0, silent: float = SILENT_SCENE) -> list[Slot]:
    """None: konuşmasız sahne (silent saniye). Replik sahne başlangıcından LEAD saniye sonra başlar.

    scene_min: seçilen video süresi / sahne sayısı. Kısa replikli sahne bu süreye uzatılır
    (kalan kısımda müzik açılır), böylece video seçilen süreden kısa kalmaz.
    """
    slots, t = [], 0.0
    for i, dur in enumerate(audio_durations):
        length = max(MIN_SCENE, LEAD + dur + TAIL) if dur else silent
        length = max(length, scene_min)
        clip = length + (XFADE if i < len(audio_durations) - 1 else 0.0)
        slots.append(Slot(round(t, 3), round(length, 3), round(clip, 3)))
        t += length
    return slots


def pick_motion(camera: str, order: int) -> str:
    c = camera.translate(TR_FOLD).lower()
    if any(k in c for k in ("uzaklas", "zoom out", "geri cekil", "acil")):
        return "zoom_out"
    if "sola" in c:
        return "pan_left"
    if "saga" in c:
        return "pan_right"
    if "yukari" in c:
        return "pan_up"
    if "asagi" in c:
        return "pan_down"
    if any(k in c for k in ("yaklas", "yakinlas", "zoom", "ice dogru", "odaklan")):
        return "zoom_in"
    if any(k in c for k in ("pan", "kaydir", "takip")):
        return "pan_right" if order % 2 else "pan_left"
    return "zoom_in" if order % 2 else "zoom_out"


def zoom_amount(seconds: float) -> float:
    lo, hi = ZOOM_RANGE
    return round(min(max(seconds * ZOOM_PER_SECOND, lo), hi), 4)


@dataclass
class Framing:
    """Aynı görselden farklı çekim: base > 1 görselin bir kısmına yakınlaşır, focus o kısmın merkezi (0-1)."""

    base: float = 1.0
    fx: float = 0.5
    fy: float = 0.5


WIDE = Framing()
# Kadraj adı -> (temel yakınlaşma, odağın dikey yeri). Yüzler karenin üst yarısında durur.
SHOTS = {"genis": (1.0, 0.5), "orta": (1.22, 0.42), "yakin": (1.5, 0.34)}


def framing_for(shot: str, fx: float) -> Framing:
    base, fy = SHOTS.get(shot, SHOTS["genis"])
    return Framing(base, min(max(fx, 0.0), 1.0) if base > 1 else 0.5, fy)


def _motion(motion: str, frames: int, zoom: float, framing: Framing = WIDE) -> tuple[str, str, str]:
    # Yumuşak başlayıp yumuşak biten ilerleme (ease-in-out); doğrusal hareket robotik görünüyordu.
    p = f"((1-cos(PI*on/{max(frames - 1, 1)}))/2)"
    if framing != WIDE:
        return _framed_motion(motion, p, zoom, framing)
    cx, cy = "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"
    full = f"{1 + zoom}"
    return {
        "zoom_in": (f"1+{zoom}*{p}", cx, cy),
        "zoom_out": (f"{full}-{zoom}*{p}", cx, cy),
        "pan_right": (full, f"(iw-iw/zoom)*{p}", cy),
        "pan_left": (full, f"(iw-iw/zoom)*(1-{p})", cy),
        "pan_down": (full, cx, f"(ih-ih/zoom)*{p}"),
        "pan_up": (full, cx, f"(ih-ih/zoom)*(1-{p})"),
    }[motion]


def _framed_motion(motion: str, p: str, zoom: float, f: Framing) -> tuple[str, str, str]:
    """Yakın/orta plan: odak noktası etrafında küçük hareket; kare görselin dışına taşmaz."""
    z = {
        "zoom_in": f"{f.base}+{zoom}*{p}",
        "zoom_out": f"{f.base + zoom}-{zoom}*{p}",
    }.get(motion, f"{f.base + zoom}")
    drift = round(zoom * 0.5, 4)
    dx = {"pan_right": f"({p}-0.5)*{drift}", "pan_left": f"(0.5-{p})*{drift}"}.get(motion, "0")
    dy = {"pan_down": f"({p}-0.5)*{drift}", "pan_up": f"(0.5-{p})*{drift}"}.get(motion, "0")
    x = f"max(0,min(iw-iw/zoom,({f.fx}+{dx})*iw-iw/zoom/2))"
    y = f"max(0,min(ih-ih/zoom,({f.fy}+{dy})*ih-ih/zoom/2))"
    return z, x, y


def render_still(
    image: Path, out: Path, seconds: float, motion: str, width: int, height: int, framing: Framing = WIDE
) -> None:
    """Görselden kamera hareketli klip. Titreme olmasın diye görsel önce iki katına büyütülür."""
    frames = max(int(round(seconds * FPS)), 2)
    z, x, y = _motion(motion, frames, zoom_amount(seconds), framing)
    vf = (
        f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width * 2}:{height * 2},"
        f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={width}x{height}:fps={FPS},"
        "format=yuv420p"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.mp4")
    run(["-i", str(image), "-vf", vf, "-frames:v", str(frames), "-an",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(tmp)])
    tmp.replace(out)


def crop_framing(image: Path, out: Path, framing: Framing, width: int, height: int) -> None:
    """Görselin kadraja (yakın/orta plan) düşen kısmı, video modeline başlangıç karesi olarak."""
    b = framing.base
    vf = (
        f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase:flags=lanczos,crop={width * 2}:{height * 2},"
        f"crop=in_w/{b}:in_h/{b}:'max(0,min(in_w-out_w,{framing.fx}*in_w-out_w/2))':"
        f"'max(0,min(in_h-out_h,{framing.fy}*in_h-out_h/2))',scale={width}:{height}:flags=lanczos"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    run(["-i", str(image), "-vf", vf, "-frames:v", "1", str(out)])


def fit_clip(segments: list[Path], out: Path, seconds: float, width: int, height: int, stretch: float = 1.0) -> None:
    """Üretilen video parçalarını tek klibe çevirir: büyütür, ortadan kırpar, FPS'e çevirir, süreyi tutturur.

    Sonraki parçalar öncekinin son karesinden başladığı için ilk kareleri atılır. stretch > 1 klibi o oranda
    yavaşlatır; klip yine kısa kalırsa son kare bekletilir.
    """
    inputs: list[str] = []
    graph = []
    for i, seg in enumerate(segments):
        inputs += ["-i", str(seg)]
        trim = "trim=start_frame=1,setpts=PTS-STARTPTS," if i else ""
        graph.append(f"[{i}:v]{trim}setsar=1[s{i}]")
    joined = "".join(f"[s{i}]" for i in range(len(segments)))
    graph.append(
        f"{joined}concat=n={len(segments)}:v=1:a=0,{f'setpts={stretch:.4f}*PTS,' if stretch > 1 else ''}"
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height},"
        f"fps={FPS},tpad=stop_mode=clone:stop_duration={seconds:.3f},format=yuv420p[v]"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.mp4")
    run([*inputs, "-filter_complex", ";".join(graph), "-map", "[v]", "-t", f"{seconds:.3f}", "-an",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(tmp)])
    tmp.replace(out)


# Hızlı kesme kadrajları (klibin kendi kadrajına göre yakınlaşma). Geniş klipte üç plan, zaten yakın olanda iki.
PUNCH_WIDE = (1.0, 1.4, 1.2)
PUNCH_CLOSE = (1.0, 1.2)
PUNCH_MIN = 1.2  # bundan kısa parça olmaz; kısa klip kesilmeden kalır


def punch_plan(seconds: float, every: float, zooms: tuple[float, ...], order: int) -> list[tuple[float, float, float]]:
    """(başlangıç, bitiş, yakınlaşma) parçaları. İlk parça hep klibin kendi kadrajı (geçişler bozulmasın);
    sonrakiler sırayla yakın / orta. order: aynı kadraj dizisi her çekimde aynı yerde tekrarlanmasın."""
    if every <= 0:
        return [(0.0, seconds, 1.0)]
    # En yakın parça sayısı: 2,9 sn'lik çekim (DG ritmi) 1,45 + 1,45 sn olur; parça PUNCH_MIN'den kısa olmaz.
    n = max(1, min(round(seconds / every), int(seconds / PUNCH_MIN)))
    step = seconds / n
    others = zooms[1:] or (1.0,)
    plan = []
    for k in range(n):
        z = 1.0 if k == 0 else others[(k - 1 + order) % len(others)]
        plan.append((round(k * step, 3), round(seconds if k == n - 1 else (k + 1) * step, 3), z))
    return plan


def punch_cuts(clip: Path, out: Path, plan: list[tuple[float, float, float]], fx: float, fy: float,
               width: int, height: int, work: Path) -> None:
    """Tek klipten hızlı kesme: aynı görüntü parça parça farklı kadrajla (geniş / yakın / orta) gösterilir.
    Hareket ve zamanlama kesintisiz sürer; yalnızca kadraj değişir."""
    n = len(plan)
    graph = [f"[0:v]split={n}" + "".join(f"[a{k}]" for k in range(n))]
    for k, (a, b, z) in enumerate(plan):
        crop = ""
        if z > 1.0:
            crop = (f"crop=iw/{z}:ih/{z}:'max(0,min(in_w-out_w,{fx}*in_w-out_w/2))':"
                    f"'max(0,min(in_h-out_h,{fy}*in_h-out_h/2))',scale={width}:{height}:flags=lanczos,")
        graph.append(f"[a{k}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,{crop}setsar=1[s{k}]")
    graph.append("".join(f"[s{k}]" for k in range(n)) + f"concat=n={n}:v=1:a=0,format=yuv420p[v]")
    work.mkdir(parents=True, exist_ok=True)
    script = work / f"{out.stem}_kesme.txt"
    script.write_text(";\n".join(graph), encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.mp4")
    run(["-i", str(clip), "-/filter_complex", script.name, "-map", "[v]", "-an", "-r", str(FPS),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-t", f"{plan[-1][1]:.3f}", str(tmp)], cwd=work)
    tmp.replace(out)
    script.unlink(missing_ok=True)


def scene_cuts(settings: list[str], hard: bool = False) -> list[bool]:
    """Aynı mekânda geçen ardışık sahneler arasında düz kesme; mekân değişince yumuşak geçiş.
    hard: çekim çekim modu (örnek kanal gibi); mekân değişse de her geçiş düz kesme, yumuşak geçiş yok."""
    if hard:
        return [False] + [True] * (len(settings) - 1)
    norm = [s.translate(TR_FOLD).lower().strip() for s in settings]
    return [False] + [bool(a) and a == b for a, b in zip(norm, norm[1:])]


def last_frame(video: Path, out: Path) -> None:
    run(["-sseof", "-0.5", "-i", str(video), "-update", "1", "-q:v", "1", str(out)])


def cover(image: Path, out: Path, width: int, height: int) -> None:
    run(["-i", str(image), "-vf",
         f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height}",
         "-frames:v", "1", "-q:v", "2", str(out)])


THUMB_FONT = Path("C:/Windows/Fonts/ARLRDBD.TTF")
THUMB_FALLBACK_FONT = Path("C:/Windows/Fonts/arialbd.ttf")


def _font_arg() -> str:
    font = THUMB_FONT if THUMB_FONT.exists() else THUMB_FALLBACK_FONT
    if not font.exists():
        return ""
    # Sürücü harfi atılır: FFmpeg filtre dilinde ':' ayraçtır; çalışma klasörü aynı sürücüde.
    return f"fontfile={font.as_posix().split(':', 1)[-1]}:"


def thumbnail(image: Path, out: Path, width: int, height: int, headline: str, title: str, badge: str, color: str,
              work: Path) -> None:
    """Kanal kapağı (örnek kanal gibi): sahne görseli, büyük sarı başlık (SLOW ENGLISH), altında beyaz merak
    cümlesi, köşede rozet.
    Metinler dosyadan okunur (tırnak ve iki nokta kaçırma derdi olmasın)."""
    work.mkdir(parents=True, exist_ok=True)
    short = min(width, height)
    hex_color = color.strip().lstrip("#") if len(color.strip().lstrip("#")) == 6 else "2F5FD0"
    font = _font_arg()
    texts = {"baslik": headline, "ifade": title, "rozet": badge}
    for name, text in texts.items():
        (work / f"kapak_{name}.txt").write_text(text, encoding="utf-8")
    filters = [f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height}"]
    # Yazının okunması için alt kısım hafif karartılır.
    filters.append(f"drawbox=x=0:y=ih*0.55:w=iw:h=ih*0.45:color=black@0.25:t=fill")
    if headline:
        filters.append(
            f"drawtext={font}textfile=kapak_baslik.txt:fontsize={int(short * 0.17)}:fontcolor=0xFFD21F:"
            f"borderw={int(short * 0.012)}:bordercolor=0x{hex_color}:x=w*0.04:y=h*0.56"
        )
    if title:
        filters.append(
            f"drawtext={font}textfile=kapak_ifade.txt:fontsize={int(short * 0.085 * min(1.0, 22 / max(len(title), 1)))}:fontcolor=white:"
            f"borderw={int(short * 0.008)}:bordercolor=0x1A1A40:x=w*0.045:y=h*0.80"
        )
    if badge:
        filters.append(
            f"drawtext={font}textfile=kapak_rozet.txt:fontsize={int(short * 0.07)}:fontcolor=white:box=1:"
            f"boxcolor=0x{hex_color}:boxborderw={int(short * 0.02)}:x=w-tw-w*0.04:y=h*0.05"
        )
    run(["-i", str(image), "-vf", ",".join(filters), "-frames:v", "1", "-q:v", "2", str(out)], cwd=work)


def shrink_image(src: Path, dst: Path, max_side: int) -> None:
    """Uzun kenarı en çok max_side olan JPEG; küçük görsel büyütülmez."""
    run(["-i", str(src), "-vf",
         f"scale=w='min(iw,{max_side})':h='min(ih,{max_side})':force_original_aspect_ratio=decrease",
         "-frames:v", "1", "-q:v", "3", str(dst)])


def brightness(src: Path) -> float | None:
    """Görselin ortalama parlaklığı (0-255). Okunamazsa None."""
    exe = tool()
    if not exe:
        return None
    proc = subprocess.run(
        [exe, "-hide_banner", "-loglevel", "error", "-i", str(src), "-vf", "scale=64:36,format=gray",
         "-frames:v", "1", "-f", "rawvideo", "-"],
        capture_output=True,
        creationflags=NO_WINDOW,
    )
    if proc.returncode != 0 or not proc.stdout:
        return None
    return sum(proc.stdout) / len(proc.stdout)


def to_voice_pcm(src: Path, dst: Path) -> None:
    run(["-i", str(src), "-ac", "1", "-ar", str(VOICE_RATE), "-sample_fmt", "s16", str(dst)])


def _pcm(path: Path, work: Path, name: str) -> array.array:
    with wave.open(str(path), "rb") as w:
        ok = (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, VOICE_RATE)
    if not ok:
        converted = work / f"pcm_{name}.wav"
        to_voice_pcm(path, converted)
        path = converted
    with wave.open(str(path), "rb") as w:
        return array.array("h", w.readframes(w.getnframes()))


def build_voice_track(parts: list[tuple[Path, float]], total: float, out: Path, work: Path,
                      effects: list[tuple[Path, float]] = (), effect_volume: float = 0.5) -> None:
    """Replikleri sahne başlangıçlarına yerleştirip tek mono iz yazar (24 kHz, 16 bit).
    effects: ses efektleri (dosya, başlangıç); effect_volume ile kısılıp konuşmanın üstüne eklenir."""
    samples = array.array("h", bytes(int(total * VOICE_RATE) * 2))
    for n, (path, start) in enumerate(parts):
        data = _pcm(path, work, str(n))
        offset = int(start * VOICE_RATE)
        end = min(offset + len(data), len(samples))
        samples[offset:end] = data[: end - offset]
    for n, (path, start) in enumerate(effects):
        data = _pcm(path, work, f"sfx_{n}")
        offset = int(start * VOICE_RATE)
        for i in range(min(len(data), len(samples) - offset)):
            samples[offset + i] = max(-32768, min(32767, samples[offset + i] + int(data[i] * effect_volume)))
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(VOICE_RATE)
        w.writeframes(samples.tobytes())


@dataclass
class Final:
    clips: list[Path]
    starts: list[float]  # her klibin final videodaki başlangıcı
    total: float
    voice: Path
    music: Path | None
    music_volume: float
    ass: Path | None  # gömülecek altyazı; None ise gömülmez
    out: Path
    # cuts[i]: i. klibe düz kesmeyle geçilir (aynı mekânda çekim değişimi). Yoksa yumuşak geçiş.
    cuts: list[bool] = field(default_factory=list)
    # Müziğin sustuğu aralıklar (sn): mekân değişimi ve sürpriz/komik an (music_stops).
    music_stops: list[tuple[float, float]] = field(default_factory=list)


CHUNK_CLIPS = 30  # bundan fazla klip görüntüsü parça parça birleştirilir (tek FFmpeg grafiği kaldırmaz)
# LTX'in sıkıştırılmış (Q4) modeli görüntüyü hafif yumuşatıyor; yalnız parlaklığa hafif keskinlik, renk ve altyazıya dokunmaz.
SHARPEN = "unsharp=5:5:0.6:5:5:0.0"


def _transition(job: Final, i: int) -> float:
    # Kesme tek karelik geçiştir; zamanlama yumuşak geçişle aynı kalır, ses ve dudak kayması olmaz.
    return 1 / FPS if i < len(job.cuts) and job.cuts[i] else XFADE


def _xfade_chain(job: Final, first: int, last: int) -> tuple[list[str], str]:
    """first..last-1 numaralı klipleri (girdi sırası 0'dan) geçişlerle zincirler; çıkış etiketini döner."""
    graph, prev = [], "[0:v]"
    for i in range(first + 1, last):
        k = i - first
        offset = job.starts[i] - job.starts[first]
        graph.append(f"{prev}[{k}:v]xfade=transition=fade:duration={_transition(job, i):.4f}:offset={offset:.3f}[x{k}]")
        prev = f"[x{k}]"
    return graph, prev


STOP_FADE = 0.3


def music_stops(settings: list[str], starts: list[float], accents: list[int]) -> list[tuple[float, float]]:
    """2 Kasım (DG karşılaştırması): müzik yeni mekâna geçerken (mini hikaye başı) ve sürpriz/komik anlarda
    kısa susar, sonra geri gelir. accents: 0'dan başlayan sahne sırası. Çakışan aralıklar birleştirilir."""
    raw = [(starts[i] - 0.6, starts[i] + 0.9) for i in range(1, len(starts)) if settings[i] != settings[i - 1]]
    raw += [(starts[i] - 0.1, starts[i] + 1.6) for i in accents if 0 <= i < len(starts)]
    merged: list[tuple[float, float]] = []
    for a, b in sorted((max(a, 0.0), b) for a, b in raw):
        if merged and a <= merged[-1][1] + STOP_FADE:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _stop_gain(stops: list[tuple[float, float]]) -> str:
    """FFmpeg volume ifadesi: aralık içinde 0, kenarlarda STOP_FADE saniyelik yumuşak iniş/çıkış, dışında 1."""
    terms = [f"clip(max(({a:.3f}-t)/{STOP_FADE},(t-{b:.3f})/{STOP_FADE}),0,1)" for a, b in stops]
    return "*".join(terms)


def _audio_graph(job: Final, voice_index: int) -> list[str]:
    stereo = "aformat=sample_rates=48000:channel_layouts=stereo"
    master = "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000"
    if not job.music:
        return [f"[{voice_index}:a]{stereo},{master}[aout]"]
    fade_out = max(job.total - 2.0, 0)
    return [
        f"[{voice_index}:a]{stereo},asplit=2[voice][key]",
        f"[{voice_index + 1}:a]{stereo},atrim=0:{job.total:.3f},asetpts=N/SR/TB,volume={job.music_volume:.3f},"
        + (f"volume='{_stop_gain(job.music_stops)}':eval=frame," if job.music_stops else "")
        + f"afade=t=in:d=1,afade=t=out:st={fade_out:.3f}:d=2[bed]",
        "[bed][key]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=400[duck]",
        f"[voice][duck]amix=inputs=2:normalize=0:duration=first,{master}[aout]",
    ]


def chunk_bounds(n: int, cuts: list[bool], size: int = CHUNK_CLIPS) -> list[int]:
    """Parça sınırları (klip sırası). Sınır tercihen düz kesmeye denk gelir; yumuşak geçiş bölünmesin."""
    bounds, a = [0], 0
    while n - a > size:
        window = [b for b in range(a + size // 2, a + size + 1) if b < len(cuts) and cuts[b]]
        a = window[-1] if window else a + size
        bounds.append(a)
    return bounds + [n]


def _video_track(job: Final, work: Path) -> Path:
    """Çok klipli videonun görüntüsü: parçalar ayrı kodlanır, sonra yeniden kodlamadan uç uca eklenir."""
    bounds = chunk_bounds(len(job.clips), job.cuts)
    parts = []
    for k, (a, b) in enumerate(zip(bounds, bounds[1:])):
        length = (job.starts[b] if b < len(job.clips) else job.total) - job.starts[a]
        graph, label = _xfade_chain(job, a, b)
        graph.append(f"{label}format=yuv420p[v]")
        part = work / f"parca_{k:03d}.mp4"
        inputs = [x for c in job.clips[a:b] for x in ("-i", str(c))]
        script = work / f"parca_{k:03d}.txt"
        script.write_text(";\n".join(graph), encoding="utf-8")
        run([*inputs, "-/filter_complex", script.name, "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "16", "-r", str(FPS), "-t", f"{length:.3f}", part.name], cwd=work)
        parts.append(part)
    listing = work / "parcalar.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    track = work / "goruntu.mp4"
    run(["-f", "concat", "-safe", "0", "-i", listing.name, "-c", "copy", track.name], cwd=work)
    for part in parts:
        part.unlink(missing_ok=True)
    return track


def compose(job: Final, work: Path) -> None:
    n = len(job.clips)
    # Keskinlik altyazıdan önce: yazılar sertleşmesin.
    filters = f"{SHARPEN},ass={job.ass.name}," if job.ass else f"{SHARPEN},"
    if n > CHUNK_CLIPS:
        inputs = ["-i", str(_video_track(job, work))]
        graph = [f"[0:v]{filters}format=yuv420p[vout]"]
        voice_index = 1
    else:
        inputs = [x for c in job.clips for x in ("-i", str(c))]
        graph, label = _xfade_chain(job, 0, n)
        graph.append(f"{label}{filters}format=yuv420p[vout]")
        voice_index = n
    inputs += ["-i", str(job.voice)]
    if job.music:
        inputs += ["-stream_loop", "-1", "-i", str(job.music)]
    graph += _audio_graph(job, voice_index)

    script = work / "graph.txt"
    script.write_text(";\n".join(graph), encoding="utf-8")
    tmp = job.out.with_suffix(".tmp.mp4")
    run(
        [*inputs, "-/filter_complex", script.name, "-map", "[vout]", "-map", "[aout]",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", str(FPS),
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-t", f"{job.total:.3f}", str(tmp)],
        cwd=work,
    )
    tmp.replace(job.out)
