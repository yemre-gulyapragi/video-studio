import os
from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("VS_DATA_DIR", ROOT_DIR / "data")).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    f"sqlite:///{DATA_DIR / 'videostudio.db'}",
    connect_args={"check_same_thread": False},
)


def init_db() -> None:
    from app import models  # noqa: F401  (tabloları kaydeder)

    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session
