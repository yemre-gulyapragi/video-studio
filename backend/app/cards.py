"""Remotion kartları: açılış, "Words in this video" kelime kartı ve kapanış (yalnızca İngilizce öğrenme kanalı).

Kartlar remotion/ klasöründeki projeden render edilir ve final videonun başına / sonuna eklenir.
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


def wrap(final: Path, out: Path, before: list[Path], after: list[Path], music: Path | None, volume: float,
         work: Path) -> None:
    """Kartları videonun önüne ve arkasına ekler. Kartların altında videonun müziği hafifçe çalar."""
    parts = [p.resolve() for p in (*before, final, *after)]
    final = final.resolve()
    inputs: list[str] = []
    for p in parts:
        inputs += ["-i", str(p)]
    graph = []
    stereo = "aformat=sample_rates=48000:channel_layouts=stereo"
    music_index = len(parts)
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music.resolve())]
    labels = []
    for i, p in enumerate(parts):
        graph.append(f"[{i}:v]fps={media.FPS},format=yuv420p,setsar=1[v{i}]")
        if p == final:
            graph.append(f"[{i}:a]{stereo}[a{i}]")
        else:
            seconds = media.probe_duration(p)
            if music:
                graph.append(
                    f"[{music_index}:a]{stereo},atrim=0:{seconds:.3f},asetpts=N/SR/TB,volume={volume:.3f},"
                    f"afade=t=in:d=0.5,afade=t=out:st={max(seconds - 0.8, 0):.3f}:d=0.8[a{i}]"
                )
            else:
                graph.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{seconds:.3f}[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    graph.append("".join(labels) + f"concat=n={len(parts)}:v=1:a=1[v][a]")
    script = work / "kartlar.txt"
    script.write_text(";\n".join(graph), encoding="utf-8")
    tmp = out.with_suffix(".tmp.mp4")
    media.run([*inputs, "-/filter_complex", script.name, "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
               "-preset", "veryfast", "-crf", "20", "-r", str(media.FPS), "-c:a", "aac", "-b:a", "192k",
               "-movflags", "+faststart", str(tmp)], cwd=work)
    tmp.replace(out)
