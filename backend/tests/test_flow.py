import os
from pathlib import Path

from fastapi.testclient import TestClient

from app import worker
from app.db import init_db
from app.main import app

init_db()
client = TestClient(app)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16
WAV = b"RIFF" + b"0" * 32


def make_character(name: str = "Ada") -> dict:
    c = client.post(
        "/api/characters", json={"name": name, "description": "kısa saçlı, 10 yaşında"}
    ).json()
    client.post(f"/api/characters/{c['id']}/images", files={"file": ("ada.png", PNG, "image/png")})
    return client.post(
        f"/api/characters/{c['id']}/voice", files={"file": ("ada.wav", WAV, "audio/wav")}
    ).json()


def complete_workflow(character_id: int, output_dir: str) -> dict:
    return client.post(
        "/api/workflows",
        json={
            "name": "Çocuk Masalları",
            "platform": "reels",
            "duration_sec": 15,
            "language": "en",
            "style": "3d",
            "content_type": "hikaye",
            "narrator_mode": "karakter",
            "narrator_character_id": character_id,
            "subtitle_style": "kelime",
            "general_prompt": "Sıcak, eğitici, 5-8 yaş",
            "scene_mode": "karma",
            "output_dir": output_dir,
            "character_ids": [character_id],
        },
    ).json()


def test_empty_workflow_lists_every_required_field():
    wf = client.post("/api/workflows", json={}).json()
    fields = {m["field"] for m in wf["missing"]}
    assert {
        "name", "platform", "duration_sec", "language", "style", "content_type",
        "narrator_mode", "subtitle_style", "general_prompt", "output_dir", "characters",
    } <= fields


def test_character_without_voice_does_not_count():
    c = client.post("/api/characters", json={"name": "Sessiz", "description": "x"}).json()
    client.post(f"/api/characters/{c['id']}/images", files={"file": ("s.png", PNG, "image/png")})
    c = client.get(f"/api/characters/{c['id']}").json()
    assert c["missing"] == ["ses"]


def test_full_mock_flow(tmp_path: Path):
    character = make_character()
    assert character["missing"] == []
    wf = complete_workflow(character["id"], str(tmp_path))
    assert wf["missing"] == []

    video = client.post(
        "/api/videos", json={"workflow_id": wf["id"], "topic": "Paylaşmayı öğrenen ayı", "story_mode": "ai"}
    ).json()
    assert video["status"] == "hikaye_onayi"

    blocked = client.post(f"/api/videos/{video['id']}/start")
    assert blocked.status_code in (409, 422)
    missing = {m["field"] for m in client.get(f"/api/videos/{video['id']}").json()["missing"]}
    assert {"story_approved", "storyboard_approved", "music_approved"} <= missing

    v = client.post(f"/api/videos/{video['id']}/approve-story").json()
    assert v["status"] == "storyboard_onayi"
    assert len(v["scenes"]) == 3  # 15 sn / 7 sn

    v = client.post(f"/api/videos/{video['id']}/approve-storyboard").json()
    assert v["status"] == "muzik_bekliyor"
    v = client.post(
        f"/api/videos/{video['id']}/music", files={"file": ("m.mp3", b"ID3" + b"0" * 16, "audio/mpeg")}
    ).json()
    assert v["status"] == "hazir" and v["missing"] == []

    v = client.post(f"/api/videos/{video['id']}/start").json()
    assert v["status"] == "kuyrukta"

    for _ in range(10):
        worker.tick()
    v = client.get(f"/api/videos/{video['id']}").json()
    assert v["status"] == "tamamlandi", v
    assert all(s["status"] == "tamamlandi" for s in v["scenes"])
    assert (Path(v["output_path"]) / "senaryo.txt").is_file()


def test_paused_job_resumes_from_remaining_scene(tmp_path: Path):
    character = make_character("Bora")
    wf = complete_workflow(character["id"], str(tmp_path))
    vid = client.post(
        "/api/videos", json={"workflow_id": wf["id"], "topic": "Uzay", "story_mode": "ai"}
    ).json()["id"]
    client.post(f"/api/videos/{vid}/approve-story")
    client.post(f"/api/videos/{vid}/approve-storyboard")
    client.post(f"/api/videos/{vid}/music", files={"file": ("m.wav", WAV, "audio/wav")})
    client.post(f"/api/videos/{vid}/start")

    worker.tick()
    client.post(f"/api/videos/{vid}/pause")
    worker.tick()
    v = client.get(f"/api/videos/{vid}").json()
    done_before = sum(s["status"] == "tamamlandi" for s in v["scenes"])
    assert v["status"] == "duraklatildi" and done_before == 1

    client.post(f"/api/videos/{vid}/resume")
    for _ in range(10):
        worker.tick()
    assert client.get(f"/api/videos/{vid}").json()["status"] == "tamamlandi"


def test_secrets_are_never_returned():
    r = client.put("/api/settings", json={"values": {"gemini_api_key": "gizli-123"}}).json()
    assert r["values"]["gemini_api_key"] == ""
    assert r["secret_set"]["gemini_api_key"] is True
    r = client.put("/api/settings", json={"values": {"gemini_api_key": ""}}).json()
    assert r["secret_set"]["gemini_api_key"] is True
    r = client.put("/api/settings", json={"clear": ["gemini_api_key"]}).json()
    assert r["secret_set"]["gemini_api_key"] is False


def test_database_file_is_not_served():
    db_name = "videostudio.db"
    assert (Path(os.environ["VS_DATA_DIR"]) / db_name).is_file()
    assert client.get(f"/files/{db_name}").status_code == 404
    assert client.get(f"/files/../{db_name}").status_code == 404


def test_slug_handles_turkish_letters():
    assert worker.slug("İstanbul'da Şeker Güğüm, Çiçek!") == "istanbul-da-seker-gugum-cicek"
    assert worker.slug("???") == "video"
