"""Remotion kartları: açılış, "Words in this video" kelime kartı ve kapanış (yalnızca İngilizce öğrenme kanalı).

Kartlar remotion/ klasöründeki projeden render edilir. Sıra: kanca (LATER IN THIS EPISODE...) -> açılış kartı ->
hikaye -> kelime kartı -> kapanış; izleyici ilk saniyelerde karta değil hikayeye bakar.
Remotion kurulu değilse ya da render başarısız olursa video kartsız teslim edilir; uzun üretim boşa gitmez.
"""

import json
import logging
import shutil
import subprocess
from pathlib import Path

from app import media, power
from app.db import ROOT_DIR

log = logging.getLogger("videostudio.cards")

PROJECT = ROOT_DIR / "remotion"
ENTRY = "src/index.ts"
TIMEOUT = 600


class CardError(Exception):
    pass


def installed() -> bool:
    return (PROJECT / "node_modules" / "@remotion" / "cli").is_dir() and shutil.which("npx") is not None


def render(card: str, props: dict, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    props_file = out.with_suffix(".json")
    props_file.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
    try:
        proc = subprocess.run(
            [shutil.which("npx"), "remotion", "render", ENTRY, card, str(out), f"--props={props_file}", "--log=error"],
            cwd=PROJECT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT,
            creationflags=power.creationflags(media.NO_WINDOW),
        )
    except subprocess.TimeoutExpired as exc:
        raise CardError(f"{card} kartı {TIMEOUT} sn'de bitmedi") from exc
    if proc.returncode != 0 or not out.exists():
        raise CardError(f"{card} kartı render edilemedi: {(proc.stderr or proc.stdout).strip()[-400:]}")


def still(card: str, props: dict, out: Path) -> None:
    """Tek kare (kapak) JPEG olarak."""
    out.parent.mkdir(parents=True, exist_ok=True)
    props_file = out.with_suffix(".json")
    props_file.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
    try:
        proc = subprocess.run(
            [shutil.which("npx"), "remotion", "still", ENTRY, card, str(out), f"--props={props_file}",
             "--image-format=jpeg", "--jpeg-quality=92", "--log=error"],
            cwd=PROJECT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT,
            creationflags=power.creationflags(media.NO_WINDOW),
        )
    except subprocess.TimeoutExpired as exc:
        raise CardError(f"{card} karesi {TIMEOUT} sn'de bitmedi") from exc
    if proc.returncode != 0 or not out.exists():
        raise CardError(f"{card} karesi render edilemedi: {(proc.stderr or proc.stdout).strip()[-400:]}")


def vocabulary(manual_story: str) -> list[dict]:
    """Hazır senaryodaki kelime listesi (word + example). Senaryo yoksa ya da bozuksa boş."""
    from app import scenario

    try:
        data = scenario._merge_parts(manual_story)
    except scenario.ScenarioError:
        return []
    return [
        {"word": str(v.get("word", "")).strip(), "example": str(v.get("example", "")).strip()}
        for v in data.get("vocabulary") or []
        if isinstance(v, dict) and str(v.get("word", "")).strip()
    ]


# Kart dosyası ya da final videonun [baş, son) aralığı (None: sonuna kadar). Üçüncü değer hız: 1.4 ise o parça
# 1.4 kat hızlı oynar (normal hızda tekrar; yavaş seslendirme gerçek konuşma hızına yaklaşır).
Piece = Path | tuple[float, float | None] | tuple[float, float, float]

REPLAY_SPEED = 1.4
REPEAT_SECONDS = (3.5, 6.0)


def repeat_seconds(audio_duration: float) -> float:
    """Sıra sende kartı: izleyicinin repliği söyleyebileceği kadar (yavaş okumadan biraz uzun)."""
    low, high = REPEAT_SECONDS
    return round(min(max(audio_duration * 1.6 + 1.0, low), high), 2)


def still_uri(video: Path, at: float, work: Path) -> str:
    """Videonun at saniyesindeki kare, Remotion props'una gömülecek JPEG data URI'si (Sıra sende arka planı)."""
    import base64

    out = work / f"kare_{at:.2f}.jpg"
    media.run(["-ss", f"{max(at, 0):.3f}", "-i", str(video.resolve()), "-frames:v", "1", "-vf", "scale=960:-2",
               "-q:v", "4", str(out)], cwd=work)
    return "data:image/jpeg;base64," + base64.b64encode(out.read_bytes()).decode()


def wrap(final: Path, out: Path, layout: list[Piece], music: Path | None, volume: float, work: Path) -> None:
    """layout sırasıyla kartları ve final videonun parçalarını birleştirir. Kartların altında müzik hafifçe çalar."""
    cards = [p.resolve() for p in layout if isinstance(p, Path)]
    spans = [p for p in layout if not isinstance(p, Path)]
    inputs = ["-i", str(final.resolve())]
    for p in cards:
        inputs += ["-i", str(p)]
    graph = []
    stereo = "aformat=sample_rates=48000:channel_layouts=stereo"
    music_index = len(cards) + 1
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music.resolve())]
    if len(spans) > 1:
        graph.append(f"[0:v]split={len(spans)}" + "".join(f"[fv{k}]" for k in range(len(spans))))
        graph.append(f"[0:a]asplit={len(spans)}" + "".join(f"[fa{k}]" for k in range(len(spans))))
    labels, card_i, span_i = [], 0, 0
    for i, piece in enumerate(layout):
        if isinstance(piece, Path):
            card_i += 1
            graph.append(f"[{card_i}:v]fps={media.FPS},format=yuv420p,setsar=1[v{i}]")
            seconds = media.probe_duration(piece)
            if music:
                graph.append(
                    f"[{music_index}:a]{stereo},atrim=0:{seconds:.3f},asetpts=N/SR/TB,volume={volume:.3f},"
                    f"afade=t=in:d=0.5,afade=t=out:st={max(seconds - 0.8, 0):.3f}:d=0.8[a{i}]"
                )
            else:
                graph.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{seconds:.3f}[a{i}]")
        else:
            start, end, *rest = piece
            speed = rest[0] if rest else 1.0
            v, a = (f"[fv{span_i}]", f"[fa{span_i}]") if len(spans) > 1 else ("[0:v]", "[0:a]")
            span_i += 1
            cut = f"start={start:.3f}" + (f":end={end:.3f}" if end is not None else "")
            fast_v = f",setpts=PTS/{speed:.3f}" if speed != 1.0 else ""
            fast_a = f",atempo={speed:.3f}" if speed != 1.0 else ""
            graph.append(f"{v}trim={cut},setpts=PTS-STARTPTS{fast_v},fps={media.FPS},format=yuv420p,setsar=1[v{i}]")
            graph.append(f"{a}atrim={cut},asetpts=PTS-STARTPTS{fast_a},{stereo}[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    graph.append("".join(labels) + f"concat=n={len(layout)}:v=1:a=1[v][a]")
    script = work / "kartlar.txt"
    script.write_text(";\n".join(graph), encoding="utf-8")
    tmp = out.with_suffix(".tmp.mp4")
    media.run([*inputs, "-/filter_complex", script.name, "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
               "-preset", "veryfast", "-crf", "20", "-r", str(media.FPS), "-c:a", "aac", "-b:a", "192k",
               "-movflags", "+faststart", str(tmp)], cwd=work)
    tmp.replace(out)
