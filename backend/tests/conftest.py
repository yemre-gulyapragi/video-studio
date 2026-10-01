import atexit
import os
import shutil
import tempfile

os.environ["VS_DATA_DIR"] = tempfile.mkdtemp(prefix="vs-test-")
os.environ["VS_FRONTEND_DIR"] = os.path.join(os.environ["VS_DATA_DIR"], "yok")


@atexit.register
def _cleanup() -> None:
    from app.db import engine  # Windows açık veritabanı dosyasını silmez

    engine.dispose()
    shutil.rmtree(os.environ["VS_DATA_DIR"], ignore_errors=True)
