"""YouTube kapakları (29 Ekim): senaryonun "thumbnails" alanındaki her fikir için FLUX ile kapağa özel bir görsel
(yüze çok yakın, abartılı ifade) çizilir, üstüne Remotion "Kapak" katmanı (konuşma balonu, SLOW ENGLISH, seviye,
kanal adı, EP etiketi) eklenir. 3 kapak: YouTube Studio'da Test ve Karşılaştır için.

Üretimin sonunda çalışır; klipler bittiği için ekran kartı boştur (imaging.render GPU geçişini kendisi yapar).
"""

import base64
import logging
import re
from pathlib import Path

from sqlmodel import Session

from app import cards, imaging, media, scenario, story
from app.db import engine
from app.models import Video, Workflow

log = logging.getLogger("videostudio.thumbs")

WIDTH, HEIGHT = 1280, 720


def channel_name(wf: Workflow) -> str:
    """Kartlarda ve kapakta görünen kanal adı: workflow adı, "(A2)" gibi ekler olmadan."""
    return re.sub(r"\s*\(.*?\)\s*", " ", wf.name or "").strip()


def plan(session: Session, v: Video, wf: Workflow) -> list[tuple[dict, list[int]]]:
    """(fikir, karakter id'leri) — balonu söyleyen karakter önde (referans 1). Adı bulunamayan karakter atlanır."""
    if v.story_mode != "senaryo":
        return []
    by_name = {name.lower(): cid for name, cid in story.speaker_options(session, wf).items() if cid}
    out = []
    for idea in scenario.thumbnails(v.manual_story):
        names = sorted(idea["characters"], key=lambda n: n.lower() != idea["speaker"].lower())
        ids = [by_name[n.lower()] for n in names if n.lower() in by_name]
        if ids:
            out.append((idea, ids))
    return out


def make(v: Video, wf: Workflow, work: Path, color: str) -> list[Path]:
    """Kapakları work/kapak_1.jpg, kapak_2.jpg ... olarak yazar ve döner. Fikir yoksa ya da FLUX/Remotion yoksa boş;
    hatalar çağırana gider (eski kapağa dönülür)."""
    if imaging.current_image_model() != "flux" or not cards.installed():
        return []
    with Session(engine) as session:
        ideas = plan(session, v, wf)
        style = imaging.style_text(wf.style, wf.custom_style)
        jobs = []
        for idea, ids in ideas:
            tags = [imaging.character_tag_for(cid) for cid in ids]
            prompt = imaging.thumbnail_prompt(style, idea["description"], tags)
            jobs.append((idea, imaging.thumbnail_job(session, ids, prompt, imaging.new_seed())))
    folder = work / "kapaklar"
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for k, (idea, job) in enumerate(jobs, 1):
        raw = folder / f"ham_{k}.png"
        raw.write_bytes(imaging.render(job))
        small = folder / f"ham_{k}.jpg"
        media.run(["-y", "-i", str(raw), "-vf", f"scale={WIDTH}:-2", "-q:v", "3", str(small)], cwd=folder)
        props = {
            "image": "data:image/jpeg;base64," + base64.b64encode(small.read_bytes()).decode(),
            "text": idea["text"], "channel": channel_name(wf), "level": wf.english_level or "A2",
            "episode": scenario.episode(v.manual_story), "color": color, "width": WIDTH, "height": HEIGHT,
        }
        cover = work / f"kapak_{k}.jpg"
        cards.still("Kapak", props, cover)
        out.append(cover)
        log.info("Kapak %s hazır: %s", k, idea["text"])
    return out
