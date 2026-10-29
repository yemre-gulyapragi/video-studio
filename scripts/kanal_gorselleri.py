"""Kanal profil fotoğrafı (800x800) ve banner'ı (2560x1440) üretir (29 Ekim, kanal adı Puddle Street English).

Görseller FLUX Kontext ile karakterlerin referans fotoğraflarından çizilir, banner'a Remotion "Banner" katmanı
eklenir. ComfyUI'yi gerekirse kendisi açar; uygulama o an görsel çiziyorsa aynı kuyruğa girer. Ekran kartı klip
üretimindeyken (LTX) çalıştırma.

Kullanım: .venv\\Scripts\\python.exe scripts\\kanal_gorselleri.py [çıktı klasörü] [--tohum N]
Her çalıştırmada farklı tohum: beğenilmezse yeniden çalıştır. Çıktı: profil_N.png, banner_N.jpg (3'er seçenek).
"""

import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from sqlmodel import Session  # noqa: E402

from app import cards, comfy, comfy_process, imaging, media, story  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Workflow  # noqa: E402

WORKFLOW_ID = 4
TITLE = "Puddle Street English"
TAGLINE = "Slow English Stories for A2 Learners"
CHOICES = 3

AVATAR = (
    "YouTube channel profile picture, square, the two characters' faces fill the center of the frame and are very "
    "close to the camera: {a} laughs with pure joy while jumping into a rain puddle in her yellow rain boots, a big "
    "sparkling water splash around her; {b} jumps next to her with his tongue out and ears flying. "
    "Bright sunny yellow and sky blue background, a small rainbow, very saturated vivid colors, bright clean "
    "lighting, simple background, nothing at the edges."
)
BANNER = (
    "Wide YouTube channel banner: a colorful friendly little street after the rain, cheerful pastel houses with "
    "colorful doors, flower boxes, puddles reflecting a blue sky with a rainbow. On the right side of the frame "
    "{a} and {b} jump into a big puddle together, laughing, water splashing high. The left half of the frame is "
    "open sky and soft distant houses, calm and uncluttered. Very saturated vivid colors, bright sunny lighting."
)


def job(session: Session, prompt: str, ids: list[int], aspect: str, seed: int) -> comfy.ImageJob:
    width, height, out_w, out_h = imaging.FLUX_SIZES[aspect]
    refs = [r for r in (imaging._reference(session, cid) for cid in ids) if r]
    return comfy.ImageJob(prompt, "", width, height, seed, model="flux", references=refs, out_width=out_w,
                          out_height=out_h)


def describe(style: str, template: str, ids: list[int], names: list[str]) -> str:
    tags = [imaging.character_tag_for(cid) for cid in ids]
    refs = [f"{n} ({t}, reference image {i + 1})" for i, (n, t) in enumerate(zip(names, tags))]
    return (f"{style}. " + template.format(a=refs[0], b=refs[1]) +
            " Keep each character's face, hair, clothes and colors exactly as in their reference image; each "
            "character appears only once. No text, no letters, no logo, no watermark.")


def main(args: list[str]) -> None:
    out = Path(args[0]) if args and not args[0].startswith("--") else Path.home() / "Desktop" / f"{TITLE} - kanal gorselleri"
    seed = int(args[args.index("--tohum") + 1]) if "--tohum" in args else imaging.new_seed()
    out.mkdir(parents=True, exist_ok=True)
    with Session(engine) as session:
        wf = session.get(Workflow, WORKFLOW_ID)
        by_name = {n.lower(): cid for n, cid in story.speaker_options(session, wf).items() if cid}  # bazıları küçük harfli
        style = imaging.style_text(wf.style, wf.custom_style)
        avatar_ids = [by_name["ellie"], by_name["muffin"]]
        banner_ids = [by_name["ellie"], by_name["max"]]
        avatar_prompt = describe(style, AVATAR, avatar_ids, ["Ellie", "Muffin the puppy"])
        banner_prompt = describe(style, BANNER, banner_ids, ["Ellie", "Max"])
        jobs = []
        for k in range(1, CHOICES + 1):
            jobs.append(("profil", k, job(session, avatar_prompt, avatar_ids, "1:1", seed + k)))
            jobs.append(("banner", k, job(session, banner_prompt, banner_ids, "16:9", seed + 100 + k)))
    color = "#7B1FE8"
    try:
        for kind, k, j in jobs:
            raw = out / f"_{kind}_{k}_ham.png"
            raw.write_bytes(imaging.render(j))
            if kind == "profil":
                media.run(["-y", "-i", str(raw), "-vf", "scale=800:800:flags=lanczos,eq=saturation=1.15",
                           str(out / f"profil_{k}.png")], cwd=out)
            else:
                big = out / f"_banner_{k}.jpg"
                media.run(["-y", "-i", str(raw), "-vf", "scale=2560:1440:flags=lanczos", "-q:v", "2", str(big)], cwd=out)
                uri = "data:image/jpeg;base64," + base64.b64encode(big.read_bytes()).decode()
                cards.still("Banner", {"image": uri, "title": TITLE, "tagline": TAGLINE, "color": color},
                            out / f"banner_{k}.jpg")
                big.unlink()
            raw.unlink()
            print(f"{kind}_{k} hazır")
    finally:
        if comfy_process.running_here():
            comfy_process.stop()  # LTX klip üretimi ComfyUI'nin RAM'ini istiyor
    for p in out.glob("*.json"):
        p.unlink()
    print(f"Tohum {seed}. Klasör: {out}")


if __name__ == "__main__":
    main(sys.argv[1:])
