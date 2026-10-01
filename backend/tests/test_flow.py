import os
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app import comfy, gemini, imaging, story, worker
from app.db import UPLOAD_DIR, engine, init_db
from app.main import app

init_db()
client = TestClient(app)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16
WAV = b"RIFF" + b"0" * 32


@pytest.fixture
def fake_gemini(monkeypatch):
    """Şemaya uyan sahte Gemini yanıtı; çağrıları kaydeder."""
    calls: list[dict] = []

    def fake(api_key, models, system, prompt, schema, timeout=180):
        calls.append({"system": system, "prompt": prompt, "schema": schema})
        if "tag" in schema["properties"]:
            return {"tag": "small girl, short hair"}, "fake-model"
        scene = schema["properties"]["scenes"]
        if "speaker" not in scene["items"]["properties"]:
            names = schema["properties"]["characters"]["items"]["properties"]["name"]["enum"]
            return {
                "characters": [{"name": n, "tag": f"tag of {n}"} for n in names],
                "scenes": [
                    {"setting": "pine forest at night", "action": f"wide shot, scene {i}", "characters": names if i == 0 else []}
                    for i in range(scene["minItems"])
                ],
            }, "fake-model"
        speakers = scene["items"]["properties"]["speaker"]["enum"]
        kinds = scene["items"]["properties"]["kind"]["enum"]
        scenes = [
            {
                "setting": "orman açıklığı",
                "description": f"an {i}",
                "speaker": speakers[i % len(speakers)],
                "line": f"Line {i}",
                "emotion": "neşe",
                "camera": "yakın plan",
                "kind": kinds[i % len(kinds)],
            }
            for i in range(scene["minItems"])
        ]
        return {"title": f"Title {len(calls)}", "summary": "Kısa özet", "scenes": scenes}, "fake-model"

    monkeypatch.setattr(gemini, "generate_json", fake)
    return calls


@pytest.fixture(autouse=True)
def fake_comfy(monkeypatch):
    """Testler gerçek ComfyUI'ı asla açmaz. renders: üretilen işler; fail ile hata verdirilir."""
    state = {"renders": [], "fail": None}

    def render(job):
        if state["fail"]:
            raise state["fail"]
        state["renders"].append(job)
        return PNG + str(len(state["renders"])).encode()

    monkeypatch.setattr(imaging, "render", render)
    monkeypatch.setattr(comfy, "free_memory", lambda base: None)
    return state


def write_stories() -> None:
    while story.tick():
        pass


def make_images() -> None:
    for _ in range(50):
        if not imaging.tick():
            return
    raise AssertionError("görsel kuyruğu bitmedi")


def make_character(name: str = "Ada") -> dict:
    c = client.post(
        "/api/characters", json={"name": name, "description": "kısa saçlı, 10 yaşında"}
    ).json()
    client.post(f"/api/characters/{c['id']}/images", files={"file": ("ada.png", PNG, "image/png")})
    return client.post(
        f"/api/characters/{c['id']}/voice", files={"file": ("ada.wav", WAV, "audio/wav")}
    ).json()


def complete_workflow(character_id: int, output_dir: str, **overrides) -> dict:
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
            **overrides,
        },
    ).json()


def ready_video(wf_id: int, topic: str) -> int:
    vid = client.post("/api/videos", json={"workflow_id": wf_id, "topic": topic, "story_mode": "ai"}).json()["id"]
    write_stories()
    client.post(f"/api/videos/{vid}/approve-story")
    make_images()
    client.post(f"/api/videos/{vid}/approve-storyboard")
    client.post(f"/api/videos/{vid}/music", files={"file": ("m.wav", WAV, "audio/wav")})
    return vid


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


def test_full_flow(tmp_path: Path, fake_gemini, fake_comfy):
    character = make_character()
    assert character["missing"] == []
    wf = complete_workflow(character["id"], str(tmp_path))
    assert wf["missing"] == []

    video = client.post(
        "/api/videos", json={"workflow_id": wf["id"], "topic": "Paylaşmayı öğrenen ayı", "story_mode": "ai"}
    ).json()
    assert video["status"] == "hikaye_yaziliyor"
    write_stories()

    v = client.get(f"/api/videos/{video['id']}").json()
    assert v["status"] == "hikaye_onayi"
    assert len(v["scenes"]) == 3  # 15 sn / 7 sn
    assert v["title"] == "Title 1" and v["story_model"] == "fake-model"
    # Anlatıcı karakter modunda konuşmacılar: karakter ve "Konuşma yok".
    assert v["scenes"][0]["speaker_character_id"] == character["id"]
    assert v["scenes"][1]["line"] == "" and v["scenes"][1]["speaker_character_id"] is None
    prompt = fake_gemini[0]["prompt"]
    assert "Paylaşmayı öğrenen ayı" in prompt and "Sıcak, eğitici" in prompt and "Ada" in prompt
    assert "İngilizce" in fake_gemini[0]["system"]

    blocked = client.post(f"/api/videos/{video['id']}/start")
    assert blocked.status_code in (409, 422)
    missing = {m["field"] for m in v["missing"]}
    assert {"story_approved", "storyboard_approved", "music_approved"} <= missing

    edited = client.put(
        f"/api/videos/{video['id']}/story",
        json={
            "title": "Ayı paylaşıyor",
            "story_summary": "özet",
            "scenes": [
                {"line": "Hello!", "speaker_character_id": character["id"], "kind": "video", "setting": "mağara"},
                {"line": "Bye!", "speaker_character_id": 99999, "kind": "kamera"},
            ],
        },
    ).json()
    assert [s["line"] for s in edited["scenes"]] == ["Hello!", "Bye!"]
    assert edited["scenes"][1]["speaker_character_id"] is None  # workflow dışı karakter kabul edilmez
    assert 'Ada: "Hello!"' in edited["script"]

    v = client.post(f"/api/videos/{video['id']}/approve-story").json()
    assert v["status"] == "gorsel_uretiliyor"
    assert len(v["scenes"]) == 2 and all(s["image_status"] == "bekliyor" for s in v["scenes"])
    assert "storyboard_approved" in {m["field"] for m in v["missing"]}
    assert client.post(f"/api/videos/{video['id']}/approve-storyboard").status_code == 409

    make_images()
    v = client.get(f"/api/videos/{video['id']}").json()
    assert v["status"] == "storyboard_onayi"
    assert all(s["image_status"] == "hazir" and s["image_path"] for s in v["scenes"])
    first, second = v["scenes"]
    assert first["image_prompt"].startswith("3d animated movie still, pixar style, vibrant colors, pine forest at night, tag of Ada")
    assert "vertical 9:16" in fake_gemini[-1]["prompt"]
    assert first["ref_character_id"] == character["id"] and second["ref_character_id"] is None
    job = fake_comfy["renders"][0]
    assert job.reference is not None
    assert (job.width, job.height, job.out_width, job.out_height) == (832, 1216, 720, 1280)
    assert comfy.build_workflow(job, "ref.png")["fit"]["inputs"]["crop"] == "center"
    assert client.get(f"/files/{first['image_path']}").status_code == 200

    old_path = second["image_path"]
    v = client.post(
        f"/api/videos/{video['id']}/scenes/{second['id']}/regenerate", json={"image_prompt": "new prompt"}
    ).json()
    regenerated = v["scenes"][1]
    assert regenerated["image_status"] == "bekliyor" and regenerated["image_seed"] != second["image_seed"]
    assert client.post(f"/api/videos/{video['id']}/approve-storyboard").status_code == 409
    make_images()
    regenerated = client.get(f"/api/videos/{video['id']}").json()["scenes"][1]
    assert regenerated["image_status"] == "hazir" and regenerated["image_path"] != old_path
    assert fake_comfy["renders"][-1].prompt == "new prompt"
    assert not (UPLOAD_DIR / old_path).exists()

    v = client.put(f"/api/videos/{video['id']}/scenes/{second['id']}", json={"kind": "video"}).json()
    assert v["scenes"][1]["kind"] == "video"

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
    text_out = (Path(v["output_path"]) / "senaryo.txt").read_text(encoding="utf-8")
    assert "Ayı paylaşıyor" in text_out and 'Ada: "Hello!"' in text_out


def test_rewrite_with_note_sends_previous_version(tmp_path: Path, fake_gemini):
    character = make_character("Mia")
    wf = complete_workflow(character["id"], str(tmp_path), narrator_mode="ayri", narrator_character_id=None)
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Yıldız", "story_mode": "ai"}).json()["id"]
    write_stories()
    assert "Anlatıcı" in fake_gemini[0]["schema"]["properties"]["scenes"]["items"]["properties"]["speaker"]["enum"]

    v = client.post(f"/api/videos/{vid}/rewrite", json={"note": "Daha komik olsun"}).json()
    assert v["status"] == "hikaye_yaziliyor"
    assert client.post(f"/api/videos/{vid}/approve-story").status_code == 409
    write_stories()

    second = fake_gemini[-1]["prompt"]
    assert "Daha komik olsun" in second and "Title 1" in second and "# Önceki versiyon" in second
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "hikaye_onayi" and v["title"] == "Title 2"


def test_gemini_error_then_retry(tmp_path: Path, monkeypatch, fake_gemini):
    character = make_character("Bulut")
    wf = complete_workflow(character["id"], str(tmp_path))
    working_fake = gemini.generate_json

    def failing(*args, **kwargs):
        raise gemini.GeminiError("503 yoğunluk")

    monkeypatch.setattr(gemini, "generate_json", failing)
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Deniz", "story_mode": "ai"}).json()["id"]
    write_stories()
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "hikaye_hatasi" and "503" in v["error"]

    monkeypatch.setattr(gemini, "generate_json", working_fake)
    client.post(f"/api/videos/{vid}/rewrite", json={})
    write_stories()
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "hikaye_onayi" and v["error"] == ""


def test_manual_story_without_key_is_split_by_sentences(tmp_path: Path):
    client.put("/api/settings", json={"clear": ["gemini_api_key"]})
    character = make_character("Kaan")
    wf = complete_workflow(character["id"], str(tmp_path), duration_sec=30)
    assert client.post(
        "/api/videos", json={"workflow_id": wf["id"], "topic": "x", "story_mode": "manuel", "manual_story": " "}
    ).status_code == 400
    vid = client.post(
        "/api/videos",
        json={
            "workflow_id": wf["id"],
            "topic": "Kayıp top",
            "story_mode": "manuel",
            "manual_story": "Kaan topunu kaybetti. Her yere baktı! Sonunda ağacın altında buldu. Çok sevindi.",
        },
    ).json()["id"]
    write_stories()
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "hikaye_onayi" and v["story_model"] == "basit bölme"
    assert [s["line"] for s in v["scenes"]] == [
        "Kaan topunu kaybetti.", "Her yere baktı!", "Sonunda ağacın altında buldu.", "Çok sevindi.",
    ]
    assert all(s["speaker_character_id"] == character["id"] for s in v["scenes"])


def test_full_video_mode_forces_video_scenes(tmp_path: Path, fake_gemini):
    character = make_character("Ece")
    wf = complete_workflow(character["id"], str(tmp_path), scene_mode="tam")
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Kek", "story_mode": "ai"}).json()["id"]
    write_stories()
    assert fake_gemini[-1]["schema"]["properties"]["scenes"]["items"]["properties"]["kind"]["enum"] == ["video"]
    scenes = client.get(f"/api/videos/{vid}").json()["scenes"]
    assert scenes and all(s["kind"] == "video" for s in scenes)


def test_bulk_topics_each_get_their_own_story(tmp_path: Path, fake_gemini):
    character = make_character("Toplu")
    wf = complete_workflow(character["id"], str(tmp_path))
    created = client.post(
        "/api/videos/bulk", json={"workflow_id": wf["id"], "topics": ["Bir", "", "İki", "Üç"]}
    ).json()
    assert [v["topic"] for v in created] == ["Bir", "İki", "Üç"]
    write_stories()
    statuses = {client.get(f"/api/videos/{v['id']}").json()["status"] for v in created}
    assert statuses == {"hikaye_onayi"}


def test_paused_job_resumes_from_remaining_scene(tmp_path: Path, fake_gemini):
    character = make_character("Bora")
    wf = complete_workflow(character["id"], str(tmp_path))
    vid = ready_video(wf["id"], "Uzay")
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


def test_gemini_retries_busy_model_then_falls_back(monkeypatch):
    seen: list[str] = []
    ok_body = {"candidates": [{"content": {"parts": [{"text": '{"scenes": []}'}]}}]}

    def fake_post(url, **kwargs):
        seen.append(url.split("/models/")[1].split(":")[0])
        if "busy" in url:
            return httpx.Response(503, json={"error": {"message": "high demand"}})
        return httpx.Response(200, json=ok_body)

    monkeypatch.setattr(gemini.httpx, "post", fake_post)
    monkeypatch.setattr(gemini, "sleep", lambda s: None)
    data, model = gemini.generate_json("k", ["busy", "lite"], "s", "p", {"type": "object"})
    assert data == {"scenes": []} and model == "lite"
    assert seen == ["busy"] * (1 + len(gemini.BACKOFF_SECONDS)) + ["lite"]

    with pytest.raises(gemini.GeminiError, match="anahtarı yok"):
        gemini.generate_json("", ["lite"], "s", "p", {})


def test_old_database_gets_new_columns():
    with engine.begin() as conn:
        conn.execute(text('ALTER TABLE scene DROP COLUMN "setting"'))
    assert "setting" not in {c["name"] for c in inspect(engine).get_columns("scene")}
    init_db()
    assert "setting" in {c["name"] for c in inspect(engine).get_columns("scene")}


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


def test_comfy_down_marks_video_and_retry_continues(tmp_path: Path, fake_gemini, fake_comfy):
    character = make_character("Defne")
    wf = complete_workflow(character["id"], str(tmp_path), platform="youtube")
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Göl", "story_mode": "ai"}).json()["id"]
    write_stories()
    client.post(f"/api/videos/{vid}/approve-story")

    fake_comfy["fail"] = comfy.ComfyUnavailable("ComfyUI kurulu değil")
    make_images()
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "gorsel_hatasi" and "kurulu değil" in v["error"]
    assert all(s["image_status"] == "bekliyor" for s in v["scenes"])

    fake_comfy["fail"] = None
    assert client.post(f"/api/videos/{vid}/retry-images").json()["status"] == "gorsel_uretiliyor"
    make_images()
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "storyboard_onayi"
    assert (fake_comfy["renders"][-1].out_width, fake_comfy["renders"][-1].out_height) == (1280, 720)

    # Tek sahnede ComfyUI hatası yalnızca o sahneyi işaretler.
    scene = v["scenes"][0]
    client.post(f"/api/videos/{vid}/scenes/{scene['id']}/regenerate", json={})
    fake_comfy["fail"] = comfy.ComfyError("yetersiz bellek")
    make_images()
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "storyboard_onayi"
    assert v["scenes"][0]["image_status"] == "hata" and "bellek" in v["scenes"][0]["image_error"]
    assert client.post(f"/api/videos/{vid}/approve-storyboard").status_code == 409

    back = client.post(f"/api/videos/{vid}/back-to-story").json()
    assert back["status"] == "hikaye_onayi"


def test_prompt_failure_marks_video(tmp_path: Path, monkeypatch, fake_gemini):
    character = make_character("Rüzgar")
    wf = complete_workflow(character["id"], str(tmp_path))
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Uçurtma", "story_mode": "ai"}).json()["id"]
    write_stories()
    client.post(f"/api/videos/{vid}/approve-story")
    monkeypatch.setattr(gemini, "generate_json", lambda *a, **k: (_ for _ in ()).throw(gemini.GeminiError("429")))
    make_images()
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "gorsel_hatasi" and "istemleri" in v["error"]


def test_character_candidates_from_description(fake_gemini, fake_comfy):
    c = client.post("/api/characters", json={"name": "Tarif", "creation_method": "tarif"}).json()
    assert client.post(f"/api/characters/{c['id']}/candidates", json={"style": "anime"}).status_code == 400
    client.put(
        f"/api/characters/{c['id']}",
        json={"name": "Tarif", "description": "kıvırcık saçlı kız", "creation_method": "tarif"},
    )
    c = client.post(f"/api/characters/{c['id']}/candidates", json={"style": "anime", "count": 2}).json()
    assert [k["status"] for k in c["candidates"]] == ["bekliyor", "bekliyor"]

    make_images()
    c = client.get(f"/api/characters/{c['id']}").json()
    assert all(k["status"] == "hazir" and k["path"] for k in c["candidates"])
    assert c["prompt_en"] == "small girl, short hair" and c["prompt_src"] == "kıvırcık saçlı kız"
    assert fake_comfy["renders"][-1].prompt.startswith("anime key visual")
    assert "small girl, short hair" in fake_comfy["renders"][-1].prompt

    chosen = client.post(f"/api/characters/{c['id']}/candidates/{c['candidates'][0]['id']}/choose").json()
    assert len(chosen["images"]) == 1 and chosen["missing"] == ["ses"]
    assert client.get(f"/files/{chosen['images'][0]['path']}").status_code == 200

    cleared = client.delete(f"/api/characters/{c['id']}/candidates").json()
    assert cleared["candidates"] == [] and len(cleared["images"]) == 1
    assert client.get(f"/files/{chosen['images'][0]['path']}").status_code == 200


def test_slug_handles_turkish_letters():
    assert worker.slug("İstanbul'da Şeker Güğüm, Çiçek!") == "istanbul-da-seker-gugum-cicek"
    assert worker.slug("???") == "video"
