"""Ev içi sahnelerde kalabalık olan videoyu düzeltir (2 Kasım: video 13-14'te yatak odası, banyoda yabancılar).

Ne yapar (uygulama kapalıyken çalıştır):
  - Ev içi mekânda kendi görseli olan çekimlerin istemindeki "arka planda insanlar" cümlesini
    EMPTY_BACKGROUND ile değiştirir, yeni tohum verir, görseli yeniden çizilecek diye işaretler.
  - Bu görseli kullanan çekimler ve klipleri de yenilenir.
  - --ses verilirse bütün replik sesleri silinir (yeni duygu ayarıyla yeniden okunur).
  - Video duraklatılmış kalır; "Devam et" önce eksik görselleri çizdirir, sonra üretim kendiliğinden sürer.

Kullanım:  .venv\\Scripts\\python scripts\\ev_ici_yenile.py 14 --ses
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from sqlmodel import Session, select  # noqa: E402

from app import imaging  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Scene, Video, now  # noqa: E402

OLD = imaging.LIVELY_BACKGROUND.split(" Background people stay")[0]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video_id", type=int)
    ap.add_argument("--ses", action="store_true", help="replik seslerini de baştan üret")
    ap.add_argument("--dene", action="store_true", help="yalnız say, değiştirme")
    args = ap.parse_args()

    with Session(engine) as session:
        v = session.get(Video, args.video_id)
        if not v:
            raise SystemExit(f"video {args.video_id} yok")
        scenes = session.exec(select(Scene).where(Scene.video_id == v.id)).all()
        redo = {s.order for s in scenes
                if not s.image_from and imaging.background_line(s.setting) == imaging.EMPTY_BACKGROUND}
        followers = [s for s in scenes if s.image_from in redo]
        print(f"{v.title}: {len(redo)} görsel yeniden çizilecek, {len(followers)} çekim bunları kullanıyor")
        if args.dene:
            return
        for s in scenes:
            if s.order in redo:
                s.image_prompt = s.image_prompt.replace(OLD, imaging.EMPTY_BACKGROUND)
                s.image_seed = imaging.new_seed()
                s.image_status, s.image_error = "yok", ""
                s.image_check, s.image_note, s.image_tries = "", "", 0
            if s.order in redo or s.image_from in redo:
                s.clip_path, s.clip_duration, s.status = None, 0, "bekliyor"
                if s.image_from in redo:
                    s.image_status = "yok"
            if args.ses:
                s.audio_path, s.audio_duration, s.words_json = None, 0, ""
            session.add(s)
        # Video duraklatılmış kalır; kullanıcı "Devam et" deyince önce görseller çizilir, sonra üretim sürer.
        v.status, v.stage, v.progress, v.error, v.updated_at = "duraklatildi", "", 0.0, "", now()
        session.add(v)
        session.commit()
        print('hazır: uygulamayı kapatıp aç, videoda "Devam et"e bas')


if __name__ == "__main__":
    main()
