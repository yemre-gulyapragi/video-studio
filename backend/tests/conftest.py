import atexit
import os
import shutil
import tempfile

import pytest

os.environ["VS_DATA_DIR"] = tempfile.mkdtemp(prefix="vs-test-")
os.environ["VS_FRONTEND_DIR"] = os.path.join(os.environ["VS_DATA_DIR"], "yok")


@atexit.register
def _cleanup() -> None:
    from app.db import engine  # Windows açık veritabanı dosyasını silmez

    engine.dispose()
    shutil.rmtree(os.environ["VS_DATA_DIR"], ignore_errors=True)


@pytest.fixture(autouse=True)
def _sdxl_images(monkeypatch):
    """Testler SDXL görsel yolunu kullanır; diskte FLUX kurulu olsa bile (FLUX testleri modeli açıkça verir)."""
    from app import imaging

    monkeypatch.setattr(imaging, "current_image_model", lambda: "sdxl")


@pytest.fixture(autouse=True)
def _no_leftover_production():
    """Testler ortak veritabanı kullanır. Yarıda bırakılan "üretiliyor" iş sonraki testte gerçek üretim sayılıp
    başka videonun görsellerini bekletmesin (imaging.next_job)."""
    yield
    from sqlmodel import Session, select

    from app.db import engine
    from app.models import Video

    with Session(engine) as session:
        for v in session.exec(select(Video).where(Video.status == "uretiliyor")):
            v.status = "duraklatildi"
            session.add(v)
        session.commit()
