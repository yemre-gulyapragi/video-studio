import os
import tempfile

os.environ["VS_DATA_DIR"] = tempfile.mkdtemp(prefix="vs-test-")
os.environ["VS_FRONTEND_DIR"] = os.path.join(os.environ["VS_DATA_DIR"], "yok")
