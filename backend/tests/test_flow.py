import base64
import importlib.util
import io
import json
import os
import subprocess
import wave
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app import (
    cards, cloud, comfy, ltx_gen, comfy_process, gemini, gpu, image_check, imaging, lips, media, power, story, subtitles, telegram_bot, validation, video_gen,
    voice, worker,
)
from app.db import UPLOAD_DIR, engine, init_db
from app.routers import settings as settings_router
from app.main import app

init_db()
client = TestClient(app)
REAL_PUNCH_CUTS = media.punch_cuts  # fake_media taklit eder; gerçek FFmpeg testi için
REAL_MAKE_CLIP = video_gen.make_clip  # fake_ltx her testte taklidiyle değiştirir
REAL_LTX_RUN = ltx_gen.run  # her testte engellenir; GPU hatasından toparlanma testi gerçeğini kullanır

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16
WAV = b"RIFF" + b"0" * 32


def write_wav(path: Path, seconds: float, rate: int = media.VOICE_RATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x10\x00" * int(seconds * rate))


@pytest.fixture
def fake_gemini(monkeypatch):
    """Şemaya uyan sahte Gemini yanıtı; çağrıları kaydeder."""
    calls: list[dict] = []

    def fake(api_key, models, system, prompt, schema, timeout=180, images=None):
        calls.append({"system": system, "prompt": prompt, "schema": schema, "images": images or []})
        if "tag" in schema["properties"]:
            return {"tag": "small girl, short hair"}, "fake-model"
        if "mood" in schema["properties"]:
            return {
                "mood": "neseli", "tempo": "orta", "genre": "ukulele", "brief": "Neşeli ukulele.",
                "changes": [{"at_sec": 7, "note": "biraz hızlanır"}],
                "track": schema["properties"]["track"]["enum"][-1], "reason": "tempo uyuyor",
                "publish": {"title": "Paylaşan ayı", "description": "Kısa masal.", "hashtags": ["masal", "#çocuk"]},
            }, "fake-model"
        if "parts" in schema["properties"]:
            n = schema["properties"]["parts"]["minItems"]
            return {
                "title": "Long Title", "summary": "Uzun özet", "theme": "mutfak",
                "parts": [{"summary": f"bölüm {i}", "setting": "mutfak"} for i in range(n)],
            }, "fake-model"
        if "teaser" in schema["properties"]:
            return {"teaser": [40, 41, 42], "after_tag": "earlier that day..."}, "fake-model"
        scene = schema["properties"]["scenes"]
        if "prompt" in scene["items"]["properties"]:
            return {"scenes": [{"prompt": f"motion {i}"} for i in range(scene["minItems"])]}, "fake-model"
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
                **({"image": "yeni" if i % 2 == 0 else "onceki", "shot": ["genis", "orta", "yakin"][i % 3]}
                   if "image" in scene["items"]["properties"] else {}),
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


REAL_REVIEW = image_check.review  # fixture değiştirmeden önceki asıl fonksiyon


@pytest.fixture(autouse=True)
def fake_image_check(monkeypatch):
    """Görsel denetimi varsayılan olarak geçer. verdicts: sırayla dönecek (geçti mi, not); calls: gelen istemler."""
    state = {"verdicts": [], "calls": []}

    def review(api_key, models, frame, refs, prompt):
        state["calls"].append({"refs": [name for name, _ in refs], "prompt": prompt})
        return state["verdicts"].pop(0) if state["verdicts"] else (True, "")

    monkeypatch.setattr(image_check, "review", review)
    return state


@pytest.fixture(autouse=True)
def fake_voice(monkeypatch):
    """Ses motorunu taklit eder: her replik için gerçek WAV yazar, kelimeleri eşit aralıkla duyar.

    state["fail_ids"]: bu sahnelerde hata; state["stop_after"]: o kadar öğeden sonra durdurulmuş sayılır.
    """
    state = {"batches": [], "fail_ids": set(), "stop_after": None, "align_error": None}

    def run_batch(command, payload, on_result, should_stop=lambda: False, **kwargs):
        state["batches"].append((command, payload))
        if command == "align" and state["align_error"]:
            raise voice.VoiceError(state["align_error"])
        for n, item in enumerate(payload["items"]):
            if state["stop_after"] is not None and n >= state["stop_after"]:
                state["stop_after"] = None
                raise voice.VoiceStopped("durduruldu")
            if should_stop():
                raise voice.VoiceStopped("durduruldu")
            if item["id"] in state["fail_ids"]:
                on_result({"id": item["id"], "ok": False, "error": "CUDA bellek yetmedi"})
            elif command == "tts":
                seconds = 0.4 * len(item["text"].split()) + 0.3
                write_wav(Path(item["out"]), seconds)
                on_result({"id": item["id"], "ok": True, "duration": seconds})
            else:
                tokens = item["text"].split()
                on_result({"id": item["id"], "ok": True,
                           "words": [{"w": t, "s": 0.4 * k, "e": 0.4 * k + 0.3} for k, t in enumerate(tokens)]})

    monkeypatch.setattr(voice, "run_batch", run_batch)
    return state


@pytest.fixture(autouse=True)
def fake_media(monkeypatch):
    """FFmpeg'i taklit eder; gerçek FFmpeg testi ayrıca var. compose çağrılarını saklar."""
    state = {"clips": [], "finals": []}

    def render_still(image, out, seconds, motion, width, height, framing=None):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"clip")
        state["clips"].append((out.name, seconds, motion, width, height))
        state.setdefault("framings", []).append(framing)

    def compose(job, work):
        state["finals"].append(job)
        job.out.write_bytes(b"final")

    monkeypatch.setattr(media, "render_still", render_still)
    monkeypatch.setattr(media, "compose", compose)
    monkeypatch.setattr(media, "cover", lambda image, out, w, h: out.write_bytes(b"jpg"))
    monkeypatch.setattr(
        media, "crop_framing",
        lambda image, out, framing, w, h: (state.setdefault("crops", []).append(framing), out.write_bytes(b"png")),
    )
    monkeypatch.setattr(media, "thumbnail", lambda image, out, *a, **k: (state.setdefault("thumbs", []).append(a), out.write_bytes(b"jpg")))

    def punch_cuts(clip, out, plan, *a):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(clip.read_bytes())
        state.setdefault("punches", []).append(plan)

    monkeypatch.setattr(media, "punch_cuts", punch_cuts)
    monkeypatch.setattr(cards, "installed", lambda: False)  # testler gerçek Remotion'u açmaz
    # Testler Wan akışını varsayar; LTX-2.3 bu bilgisayarda kurulu olsa da gerçek LTX asla açılmaz.
    monkeypatch.setitem(settings_router.DEFAULTS, "video_model", "wan_hizli")
    monkeypatch.setattr(ltx_gen, "run", lambda *a, **k: pytest.fail("gerçek LTX çağrılmamalı"))
    return state


@pytest.fixture(autouse=True)
def fake_ltx(monkeypatch):
    """LTX-Video'yu taklit eder. clips: (istem, tohum, süre, oran, dosya, boyut); missing: model kurulu değil."""
    state = {"clips": [], "missing": False}
    real_status = comfy_process.model_status

    def make_clip(image, prompt, seed, seconds, aspect, out, out_size, work, should_stop=lambda: False):
        if should_stop():
            raise comfy.ComfyStopped("durduruldu")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"ltx")
        state["clips"].append((prompt, seed, seconds, aspect, out.name, out_size))

    monkeypatch.setattr(video_gen, "make_clip", make_clip)
    monkeypatch.setattr(comfy_process, "model_status", lambda: {**real_status(), "ltxv": not state["missing"], "wan": not state["missing"], "wan_hizli": not state["missing"]})
    return state


@pytest.fixture(autouse=True)
def fake_lips(monkeypatch):
    """Dudak motorunu taklit eder. no_face: yüz bulunamayan sahneler; fail_ids: hata veren sahneler."""
    state = {"batches": [], "no_face": set(), "fail_ids": set()}

    def run(items, on_result, should_stop=lambda: False):
        state["batches"].append(items)
        for item in items:
            if should_stop():
                raise voice.VoiceStopped("durduruldu")
            if item["id"] in state["fail_ids"]:
                on_result({"id": item["id"], "ok": False, "error": "CUDA bellek yetmedi"})
            elif item["id"] in state["no_face"]:
                on_result({"id": item["id"], "ok": True, "skipped": True, "note": "Yüz bulunamadı (%10)"})
            else:
                Path(item["out"]).write_bytes(b"lips")
                on_result({"id": item["id"], "ok": True, "face_share": 1.0})

    monkeypatch.setattr(lips, "run", run)
    return state


@pytest.fixture(autouse=True)
def fake_power(monkeypatch):
    """Gerçek shutdown asla çalışmaz; tam ekran ve program listesi sahte. commands: _run'a gidenler."""
    state = {"commands": [], "foreground": 0, "programs": set()}
    power.reset()
    # Isı molası yalnızca kendi testinde açılır; yoksa çok sahneli testler molaya takılır.
    client.put("/api/settings", json={"values": {"thermal_break_every": "0"}})
    monkeypatch.setattr(power, "_run", lambda args: state["commands"].append(args))
    monkeypatch.setattr(power, "foreground_state", lambda: state["foreground"])
    monkeypatch.setattr(power, "running_programs", lambda: set(state["programs"]))
    yield state
    power.reset()


def write_stories() -> None:
    while story.tick():
        pass


def make_images(ticks: int = 50) -> None:
    for _ in range(ticks):
        if not imaging.tick():
            return
    raise AssertionError("görsel kuyruğu bitmedi")


def produce(video_id: int, ticks: int = 60) -> dict:
    for _ in range(ticks):
        worker.tick()
        v = client.get(f"/api/videos/{video_id}").json()
        if v["status"] not in ("kuyrukta", "uretiliyor"):
            return v
    raise AssertionError("üretim bitmedi")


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


def test_full_flow(tmp_path: Path, monkeypatch, fake_gemini, fake_comfy, fake_voice, fake_media, fake_ltx, fake_lips):
    monkeypatch.setattr(video_gen, "current_model", lambda: "wan")  # MuseTalk yolu (hızlı animasyonda dudak yok)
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
    assert worker.awake_needed()  # görsel çizilirken Windows uyumaz

    make_images()
    v = client.get(f"/api/videos/{video['id']}").json()
    assert v["status"] == "storyboard_onayi"
    assert not worker.awake_needed()  # onay beklerken uyuyabilir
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
    assert worker.awake_needed()  # yeniden üretilen sahne çizilirken de uyumaz
    make_images()
    regenerated = client.get(f"/api/videos/{video['id']}").json()["scenes"][1]
    assert regenerated["image_status"] == "hazir" and regenerated["image_path"] != old_path
    assert fake_comfy["renders"][-1].prompt == "new prompt"
    assert not (UPLOAD_DIR / old_path).exists()

    v = client.put(f"/api/videos/{video['id']}/scenes/{second['id']}", json={"kind": "video"}).json()
    assert v["scenes"][1]["kind"] == "video"

    calm = client.post("/api/music", files={"file": ("calm.mp3", b"ID3" + b"0" * 16, "audio/mpeg")},
                       data={"title": "Sakin piyano", "mood": "sakin", "tempo": "yavas", "genre": "piyano"}).json()
    happy = client.post("/api/music", files={"file": ("happy.mp3", b"ID3" + b"1" * 16, "audio/mpeg")},
                        data={"title": "Neşeli ukulele", "mood": "neseli", "tempo": "orta", "genre": "ukulele"}).json()
    v = client.post(f"/api/videos/{video['id']}/approve-storyboard").json()
    assert v["status"] == "muzik_bekliyor" and v["music_brief"] == ""
    write_stories()  # Gemini sırası müzik tarifini de yazar
    v = client.get(f"/api/videos/{video['id']}").json()
    assert "Neşeli ukulele." in v["music_brief"] and "7. sn" in v["music_brief"]
    assert v["music_suggested"]["id"] == happy["id"]
    music_prompt = json.loads(fake_gemini[-1]["prompt"])
    assert {t["title"] for t in music_prompt["library"]} == {"Sakin piyano", "Neşeli ukulele"}
    assert "#masal #çocuk" in v["publish_text"]
    assert "music_approved" in {m["field"] for m in v["missing"]}
    assert client.post(f"/api/videos/{video['id']}/start").status_code == 422

    v = client.post(f"/api/videos/{video['id']}/music/approve", json={"track_id": calm["id"]}).json()
    assert v["status"] == "hazir" and v["missing"] == [] and v["music_track"]["title"] == "Sakin piyano"
    v = client.post(
        f"/api/videos/{video['id']}/music", files={"file": ("own.mp3", b"ID3" + b"2" * 16, "audio/mpeg")}
    ).json()
    own = v["music_path"]
    assert v["music_track"] is None and own.startswith(f"videos/{video['id']}/")
    v = client.post(f"/api/videos/{video['id']}/music/approve", json={"track_id": happy["id"]}).json()
    assert not (UPLOAD_DIR / own).exists() and (UPLOAD_DIR / calm["path"]).exists()

    v = client.post(f"/api/videos/{video['id']}/start").json()
    assert v["status"] == "kuyrukta"
    produce(video["id"])
    v = client.get(f"/api/videos/{video['id']}").json()
    assert v["status"] == "tamamlandi", v
    assert v["progress"] == 1.0 and all(s["status"] == "tamamlandi" for s in v["scenes"])

    tts = next(p for c, p in fake_voice["batches"] if c == "tts")
    assert tts["language"] == "en" and [i["text"] for i in tts["items"]] == ["Hello!", "Bye!"]
    # Sahne 2 workflow dışı konuşmacıdan anlatıcıya düştü; anlatıcı karakter modunda o da Ada'nın sesi.
    voice_file = character["voice_path"].split("/")[-1]
    assert all(i["voice"].endswith(voice_file) for i in tts["items"])
    final = fake_media["finals"][-1]
    assert final.music == UPLOAD_DIR / happy["path"] and final.ass is not None
    # 15 sn'lik workflow, iki kısa replik: her sahne 7.5 sn'ye uzar, video seçilen süreyi tutar.
    assert len(final.clips) == 2 and final.starts == [0, 7.5]
    assert final.total == 15
    # İki sahne de "video": LTX istemleri tek Gemini çağrısıyla yazıldı, kamera hareketi kullanılmadı.
    assert fake_media["clips"] == []
    assert [c[0] for c in fake_ltx["clips"]] == ["motion 0", "motion 1"]
    assert fake_ltx["clips"][0][2:] == (7.5 + media.XFADE, "9:16", "sahne_01.mp4", (1080, 1920))
    ltx_call = next(c for c in fake_gemini if "image-to-video model" in c["system"])
    assert [s["speaking_character"] for s in json.loads(ltx_call["prompt"])["scenes"]] == ["Ada", ""]
    assert [s["video_prompt"] for s in v["scenes"]] == ["motion 0", "motion 1"]
    # Ağız yalnızca ekranda konuşan karakterde oynar; 3D stilde MuseTalk, yüz bulunamazsa basit ağız hareketi.
    (lip_items,) = fake_lips["batches"]
    assert [(i["id"], i["mode"], i["fallback"]) for i in lip_items] == [(v["scenes"][0]["id"], "musetalk", "mouth")]
    assert lip_items[0]["audio_start"] == media.LEAD and lip_items[0]["video"].endswith("sahne_01.mp4")
    assert [s["lip_status"] for s in v["scenes"]] == ["tamam", ""]
    assert final.clips[0].name == "sahne_01_dudak.mp4" and final.clips[1].name == "sahne_02.mp4"

    out = Path(v["output_path"])
    # Videolar ara klasör olmadan doğrudan workflow klasörüne düşer (1 Kasım).
    assert out.parent == tmp_path and out.name.endswith("_paylasmayi-ogrenen-ayi")
    for name in ("final.mp4", "kapak.jpg", "senaryo.txt", "baslik_aciklama.txt", "altyazi.srt",
                 "sahneler/sahne_01.png", "sahneler/sahne_01.mp4", "ses/replik_01.wav"):
        assert (out / name).is_file(), name
    text_out = (out / "senaryo.txt").read_text(encoding="utf-8")
    assert "Ayı paylaşıyor" in text_out and 'Ada: "Hello!"' in text_out
    assert "Hello!" in (out / "altyazi.srt").read_text(encoding="utf-8")
    publish = (out / "baslik_aciklama.txt").read_text(encoding="utf-8")
    assert "Paylaşan ayı" in publish and publish.rstrip().endswith(worker.AI_NOTICE["en"])
    assert client.get(f"/api/videos/{video['id']}/output/final.mp4").content == b"final"
    assert client.get(f"/api/videos/{video['id']}/output/..%2Fsecret").status_code == 404

    client.delete(f"/api/videos/{video['id']}")
    assert not (UPLOAD_DIR / "videos" / str(video["id"])).exists()
    assert (UPLOAD_DIR / happy["path"]).exists()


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


def test_mixed_mode_limits_video_scenes_to_half_preferring_speakers():
    from app.story import limit_video_scenes

    speakers = {"Ada": 1, "Anlatıcı": None, "Konuşma yok": None}
    scenes = [
        {"kind": "video", "speaker": "Anlatıcı", "line": "Bir varmış."},
        {"kind": "video", "speaker": "Ada", "line": "Merhaba!"},
        {"kind": "video", "speaker": "Konuşma yok", "line": ""},
        {"kind": "video", "speaker": "Ada", "line": "Hadi gidelim."},
        {"kind": "video", "speaker": "Ada", "line": ""},
    ]
    limit_video_scenes(scenes, speakers)
    # 5 sahnede en çok 3 video: önce Ada'nın konuştuğu iki sahne, sonra sıradaki ilk sahne.
    assert [s["kind"] for s in scenes] == ["video", "video", "kamera", "video", "kamera"]

    few = [{"kind": "video", "speaker": "Anlatıcı", "line": "x"}, {"kind": "kamera", "speaker": "Ada", "line": "y"}]
    limit_video_scenes(few, speakers)
    assert [s["kind"] for s in few] == ["video", "kamera"]  # yarıdan azsa dokunulmaz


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


def test_paused_job_resumes_from_remaining_line_and_clip(tmp_path: Path, fake_gemini, fake_voice, fake_media, fake_ltx):
    character = make_character("Bora")
    wf = complete_workflow(character["id"], str(tmp_path), narrator_mode="ayri", narrator_character_id=None)
    client.post(f"/api/workflows/{wf['id']}/narrator-voice", files={"file": ("anlatici.wav", WAV, "audio/wav")})
    vid = ready_video(wf["id"], "Uzay")
    client.post(f"/api/videos/{vid}/start")
    lines = [s for s in client.get(f"/api/videos/{vid}").json()["scenes"] if s["line"]]
    assert len(lines) >= 2

    # Seslendirme ilk replikten sonra durdurulur (duraklat): biten replik kalır.
    fake_voice["stop_after"] = 1
    worker.tick()
    client.post(f"/api/videos/{vid}/pause")
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "duraklatildi" and v["stage"] == "ses"
    assert sum(bool(s["audio_path"]) for s in v["scenes"]) == 1
    worker.tick()  # duraklatılmış iş ilerlemez
    assert sum(bool(s["audio_path"]) for s in client.get(f"/api/videos/{vid}").json()["scenes"]) == 1

    client.post(f"/api/videos/{vid}/resume")
    worker.tick()
    second = fake_voice["batches"][-1][1]["items"]
    assert [i["id"] for i in second] == [s["id"] for s in lines[1:]]
    worker.tick()  # altyazı
    worker.tick()  # video sahnelerinin LTX istemleri
    worker.tick()  # ilk klip
    client.post(f"/api/videos/{vid}/pause")
    worker.tick()
    assert len(fake_media["clips"]) + len(fake_ltx["clips"]) == 1

    client.post(f"/api/videos/{vid}/resume")
    v = produce(vid)
    assert v["status"] == "tamamlandi"
    assert len(fake_media["clips"]) + len(fake_ltx["clips"]) == len(v["scenes"])
    kinds = [s["kind"] for s in v["scenes"]]
    assert len(fake_ltx["clips"]) == kinds.count("video") and len(fake_media["clips"]) == kinds.count("kamera")
    # Ayrı anlatıcı modunda karakter satırı karakter sesiyle, anlatıcı satırı anlatıcı sesiyle okunur.
    voices = {i["id"]: i["voice"] for c, p in fake_voice["batches"] if c == "tts" for i in p["items"]}
    by_speaker = {s["speaker_character_id"]: voices[s["id"]] for s in lines}
    assert by_speaker[character["id"]].endswith("_ada.wav")
    assert by_speaker[None].endswith("_anlatici.wav")


def test_voice_error_marks_video_and_resume_retries(tmp_path: Path, fake_gemini, fake_voice):
    character = make_character("Ceren")
    wf = complete_workflow(character["id"], str(tmp_path))
    vid = ready_video(wf["id"], "Bulutlar")
    client.post(f"/api/videos/{vid}/start")
    first_line = next(s for s in client.get(f"/api/videos/{vid}").json()["scenes"] if s["line"])
    fake_voice["fail_ids"] = {first_line["id"]}
    v = produce(vid)
    assert v["status"] == "hata" and "CUDA bellek" in v["error"]

    fake_voice["fail_ids"] = set()
    assert client.post(f"/api/videos/{vid}/resume").json()["status"] == "kuyrukta"
    assert produce(vid)["status"] == "tamamlandi"


def test_video_scenes_lip_sync_and_missing_ltx(tmp_path: Path, monkeypatch, fake_gemini, fake_ltx, fake_lips, fake_media):
    monkeypatch.setattr(video_gen, "current_model", lambda: "wan")
    character = make_character("Deniz")
    wf = complete_workflow(character["id"], str(tmp_path), style="gercekci", scene_mode="tam", duration_sec=30)
    vid = ready_video(wf["id"], "Fener")
    scenes = client.get(f"/api/videos/{vid}").json()["scenes"]
    talking = [s for s in scenes if s["speaker_character_id"] and s["line"]]
    assert len(talking) >= 2 and all(s["kind"] == "video" for s in scenes)

    # LTX kurulu değilse iş anlaşılır hatayla durur; kurulunca kaldığı yerden devam eder.
    fake_ltx["missing"] = True
    client.post(f"/api/videos/{vid}/start")
    v = produce(vid)
    assert v["status"] == "hata" and "kurulu değil" in v["error"]
    fake_ltx["missing"] = False

    # Dudak motoru bir sahnede hata verir: iş durur, klipler yeniden üretilmez.
    fake_lips["fail_ids"] = {talking[0]["id"]}
    fake_lips["no_face"] = {talking[1]["id"]}
    client.post(f"/api/videos/{vid}/resume")
    v = produce(vid)
    assert v["status"] == "hata" and "Dudak senkronu" in v["error"] and v["stage"] == "dudak"
    clips_before = len(fake_ltx["clips"])
    assert clips_before == len(scenes) and fake_media["clips"] == []

    fake_lips["fail_ids"] = set()
    client.post(f"/api/videos/{vid}/resume")
    v = produce(vid)
    assert v["status"] == "tamamlandi" and len(fake_ltx["clips"]) == clips_before
    assert all(i["mode"] == "musetalk" for batch in fake_lips["batches"] for i in batch)
    # İkinci denemede yalnızca bitmemiş sahne gider; yüz bulunamayan sahne atlanır ve not düşülür.
    assert [i["id"] for i in fake_lips["batches"][-1]] == [talking[0]["id"]]
    by_id = {s["id"]: s for s in v["scenes"]}
    assert by_id[talking[0]["id"]]["lip_status"] == "tamam"
    assert by_id[talking[0]["id"]]["clip_path"].endswith("_dudak.mp4")
    skipped = by_id[talking[1]["id"]]
    assert skipped["lip_status"] == "atlandi" and "Yüz bulunamadı" in skipped["lip_note"]
    assert skipped["clip_path"].endswith(".mp4") and not skipped["clip_path"].endswith("_dudak.mp4")
    assert all(s["lip_status"] == "" for s in v["scenes"] if s["id"] not in {t["id"] for t in talking})
    publish = (Path(v["output_path"]) / "baslik_aciklama.txt").read_text(encoding="utf-8")
    assert publish.count(worker.AI_NOTICE["en"]) == 1


def test_multi_character_scene_uses_regions(monkeypatch, tmp_path: Path):
    # Tek karakterde etiket istemde kalır; iki karakterde her etiket kendi şeridine gider.
    prompt, regions = imaging.scene_prompt("3d", "wide shot, two kids", "room", [(1, "red boy")])
    assert prompt == "3d, room, red boy, wide shot, two kids, highly detailed" and regions == ""
    prompt, regions = imaging.scene_prompt("3d", "the boy and the girl", "room", [(1, "red boy"), (2, "purple girl")])
    assert "red boy" not in prompt and "2 characters side by side" in prompt
    assert [r["character_id"] for r in json.loads(regions)] == [1, 2] and "purple girl" in json.loads(regions)[1]["prompt"]

    job = comfy.ImageJob("p", "n", 1216, 832, 1, regions=[comfy.Region("boy", Path("a.png")), comfy.Region("girl")])
    flow = comfy.build_workflow(job, "ignored.png", ["a.png", None])
    assert comfy.strips(1216, 2) == [(0, 608), (608, 608)]
    assert flow["mask1"]["inputs"]["x"] == 608 and flow["mask1_s"]["inputs"]["width"] == 608
    assert flow["ipa0"]["inputs"]["attn_mask"] == ["mask0", 0] and "ipa1" not in flow and "ipa" not in flow
    assert flow["sample"]["inputs"]["model"] == ["ipa0", 0] and flow["sample"]["inputs"]["positive"] == ["pos1_c", 0]
    for node in flow.values():
        for value in node["inputs"].values():
            if isinstance(value, list):
                assert value[0] in flow

    # LTX istemi yazılırken sahne görselleri Gemini'ye eklenir; görseli olmayan sahne atlanır.
    from app.models import Scene

    image = UPLOAD_DIR / "videos" / "test_regions" / "a.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(PNG)
    monkeypatch.setattr(media, "shrink_image", lambda src, dst, side: dst.write_bytes(b"jpg:" + src.name.encode()))
    scenes = [Scene(id=1, video_id=1, image_path="videos/test_regions/a.png"), Scene(id=2, video_id=1, image_path=None)]
    assert video_gen.scene_images(scenes) == {1: b"jpg:a.png"}


def test_ltx_segment_with_fake_text_is_rerendered(monkeypatch, tmp_path: Path):
    seeds: list[int] = []

    def render(image, prompt, w, h, frames, seed, should_stop, model="ltx"):
        seeds.append(seed)
        return b"seed %d" % seed

    monkeypatch.setattr(video_gen, "render_segment", render)
    monkeypatch.setattr(video_gen, "has_fake_text", lambda path: path.read_bytes() != b"seed 1007")
    monkeypatch.setattr(media, "fit_clip", lambda segments, out, *a, **k: out.write_bytes(segments[0].read_bytes()))
    out = tmp_path / "sahne_01.mp4"
    REAL_MAKE_CLIP(tmp_path / "img.png", "p", 7, 3.0, "16:9", out, (1920, 1080), tmp_path)
    assert seeds == [7, 1007] and out.read_bytes() == b"seed 1007"

    # Her denemede yazı çıkarsa son deneme kullanılır; iş durmaz.
    seeds.clear()
    monkeypatch.setattr(video_gen, "has_fake_text", lambda path: True)
    REAL_MAKE_CLIP(tmp_path / "img.png", "p", 8, 3.0, "16:9", tmp_path / "sahne_02.mp4", (1920, 1080), tmp_path)
    assert seeds == [8, 1008, 2008] and not list(tmp_path.glob("*.tmp.mp4"))


def test_ltx_plan_and_workflow():
    assert video_gen.frames_for(7.75) == [193]
    assert video_gen.frames_for(3.0) == [73]
    plan = video_gen.frames_for(10.0)
    assert plan == [121, 121] and sum(plan) - (len(plan) - 1) >= 10.0 * video_gen.GEN_FPS
    assert all((f - 1) % 8 == 0 and f <= video_gen.MAX_FRAMES for f in video_gen.frames_for(31.3))
    assert video_gen.size_for("16:9") == video_gen.SIZES["16:9"] and video_gen.size_for("?") == video_gen.SIZES["9:16"]
    w, h = video_gen.SIZES["9:16"]
    assert w % 32 == 0 and h % 32 == 0 and w < h
    flow = video_gen.build_workflow("a girl waves", "img.png", w, h, 97, 7)
    assert flow["ckpt"]["inputs"]["ckpt_name"] == comfy.LTX_CHECKPOINT
    assert flow["te"]["inputs"] == {"clip_name": comfy.LTX_TEXT_ENCODER, "type": "ltxv", "device": "default"}
    assert flow["i2v"]["inputs"]["length"] == 97 and flow["sample"]["inputs"]["noise_seed"] == 7
    assert flow["sample"]["inputs"]["cfg"] == 1.0 and flow["save"]["inputs"]["format"] == "mp4"
    for node in flow.values():
        for value in node["inputs"].values():
            if isinstance(value, list):
                assert value[0] in flow

    # Wan 2.2: kare sayısı 4k+1, parça en çok 121 kare; LTX'in kısıtları istemde yok.
    assert video_gen.frames_for(3.0, "wan") == [73] and video_gen.frames_for(7.75, "wan") == [97, 97]
    assert all((f - 1) % 4 == 0 and f <= video_gen.WAN_MAX_FRAMES for f in video_gen.frames_for(31.3, "wan"))
    assert all(v % 32 == 0 for size in video_gen.WAN_SIZES.values() for v in size)
    wan = video_gen.build_wan_workflow("a girl waves", "img.png", 704, 1280, 121, 7)
    assert wan["unet"]["inputs"]["unet_name"] == comfy.WAN_MODEL and wan["i2v"]["inputs"]["length"] == 121
    assert all(v[0] in wan for n in wan.values() for v in n["inputs"].values() if isinstance(v, list))
    assert "no jumping" in video_gen.prompt_system("ltx") and "no jumping" not in video_gen.prompt_system("wan")
    assert "{" not in video_gen.prompt_system("wan")

    from app.models import Scene, Workflow
    from app.validation import estimate_minutes

    full = estimate_minutes(Workflow(duration_sec=30, scene_mode="tam", style="gercekci"))
    mixed = estimate_minutes(Workflow(duration_sec=30, scene_mode="karma", style="3d"))
    assert full > mixed > 0
    still = [Scene(video_id=1, order=i, kind="kamera", line="") for i in range(4)]
    assert estimate_minutes(Workflow(duration_sec=30, scene_mode="karma"), still) < mixed
    ltx = estimate_minutes(Workflow(duration_sec=30, scene_mode="karma", style="3d"), video_model="ltx")
    wan = estimate_minutes(Workflow(duration_sec=30, scene_mode="karma", style="3d"), video_model="wan")
    assert wan > 5 * ltx


@pytest.mark.skipif(not (media.tool() and media.tool("ffprobe")), reason="FFmpeg yok")
def test_real_ffmpeg_ltx_segments_are_chained_and_fitted(tmp_path: Path, monkeypatch):
    """Gerçek FFmpeg: iki LTX parçası (sahte) son kareden zincirlenir, final boyuta ve süreye uydurulur."""
    monkeypatch.undo()
    image = tmp_path / "scene.png"
    media.run(["-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=1", "-frames:v", "1", str(image)])
    calls = []

    def render_segment(start, prompt, width, height, frames, seed, should_stop, model="ltx"):
        calls.append((start.name, frames, seed))
        seg = tmp_path / f"raw{len(calls)}.mp4"
        media.run(["-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate={video_gen.GEN_FPS}",
                   "-frames:v", str(frames), "-pix_fmt", "yuv420p", str(seg)])
        return seg.read_bytes()

    monkeypatch.setattr(video_gen, "render_segment", render_segment)
    work = tmp_path / "work"
    work.mkdir()
    out = tmp_path / "sahne_01.mp4"
    video_gen.make_clip(image, "waves", 5, 10.0, "9:16", out, (540, 960), work)
    assert [c[1:] for c in calls] == [(121, 5), (121, 6)]
    assert calls[0][0] == "scene.png" and calls[1][0].endswith("_son.png")
    assert media.probe_duration(out) == pytest.approx(10.0, abs=0.05)
    probe = subprocess.run(
        [media.tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate",
         "-of", "csv=p=0", str(out)],
        capture_output=True, text=True, check=True,
    ).stdout
    assert probe.strip() == f"540,960,{media.FPS}/1"

    # Biten parçalar yeniden üretilmez (iş kesilip devam ettiğinde).
    video_gen.make_clip(image, "waves", 5, 10.0, "9:16", out, (540, 960), work)
    assert len(calls) == 2


def test_subtitles_keep_script_words_when_whisper_mishears():
    heard = [{"w": "Merhaba", "s": 0.1, "e": 0.5}, {"w": "benim", "s": 0.6, "e": 0.9},
             {"w": "adım", "s": 1.0, "e": 1.3}, {"w": "Pıtır", "s": 1.4, "e": 1.7}, {"w": "cık", "s": 1.7, "e": 2.0}]
    words = subtitles.align("Merhaba, benim adım Pıtırcık!", heard, 2.3)
    assert [w.text for w in words] == ["Merhaba,", "benim", "adım", "Pıtırcık!"]
    assert words[0].start == pytest.approx(0.1) and words[2].end == pytest.approx(1.3)
    assert words[3].start == pytest.approx(1.4) and words[3].end == pytest.approx(2.0)
    assert all(a.end <= b.start for a, b in zip(words, words[1:]))

    missing = subtitles.align("bir iki üç dört", [{"w": "bir", "s": 0.0, "e": 0.3}, {"w": "dört", "s": 1.5, "e": 1.8}], 2.0)
    assert [w.text for w in missing] == ["bir", "iki", "üç", "dört"]
    assert 0.3 <= missing[1].start < missing[2].start < 1.5

    guessed = subtitles.align("hiç duyulmadı", [], 1.0)
    assert len(guessed) == 2 and guessed[-1].end <= 1.0

    cues = subtitles.cues(words, 3, 16, 3.0)
    assert [c.text for c in cues] == ["Merhaba,", "benim adım", "Pıtırcık!"]
    ass = subtitles.ass_word_by_word(cues, 1080, 1920, "tr")
    assert "PITIRCIK!" in ass and "BENİM" in ass and "ADIM" in ass and subtitles.HIGHLIGHT in ass
    assert ass.count("Dialogue:") == 4
    srt = subtitles.srt(cues)
    assert srt.startswith("1\n00:00:00,100 --> ") and "3\n" in srt and "benim adım\n" in srt


def test_timeline_and_camera_motion():
    slots = media.timeline([2.0, None, 0.5])
    assert [s.start for s in slots] == [0, 2.75, 2.75 + media.SILENT_SCENE]
    assert slots[0].clip == pytest.approx(2.75 + media.XFADE) and slots[-1].clip == media.MIN_SCENE
    slots = media.timeline([2.0, None, 5.5], scene_min=4.0)
    assert [s.length for s in slots] == [4.0, 4.0, 6.25]
    assert media.pick_motion("geniş plan, yavaş yaklaşma", 2) == "zoom_in"
    assert media.pick_motion("Sola pan", 1) == "pan_left"
    assert media.pick_motion("uzaklaşan kamera", 1) == "zoom_out"
    assert media.pick_motion("", 1) == "zoom_in" and media.pick_motion("", 2) == "zoom_out"
    assert media.scene_cuts(["Orman, gece", "orman, gece", "Ev", "", ""]) == [False, True, False, False, False]
    assert media.zoom_amount(1) == media.ZOOM_RANGE[0] and media.zoom_amount(60) == media.ZOOM_RANGE[1]


def test_music_suggestion_when_gemini_fails_and_track_delete(tmp_path: Path, monkeypatch, fake_gemini):
    working = gemini.generate_json

    def no_music(api_key, models, system, prompt, schema, timeout=180, images=None):
        if "mood" in schema["properties"]:
            raise gemini.GeminiError("429 kota")
        return working(api_key, models, system, prompt, schema, timeout, images)

    monkeypatch.setattr(gemini, "generate_json", no_music)
    character = make_character("Lale")
    wf = complete_workflow(character["id"], str(tmp_path))
    assert client.post("/api/music", files={"file": ("x.txt", b"x", "text/plain")}).status_code == 400
    assert client.post("/api/music", files={"file": ("x.mp3", b"ID3", "audio/mpeg")}, data={"mood": "yok"}).status_code == 400
    track = client.post("/api/music", files={"file": ("joy.mp3", b"ID3" + b"9" * 16, "audio/mpeg")},
                        data={"mood": "neseli", "tempo": "orta"}).json()
    assert track["title"] == "joy" and track["used_by"] == 0
    edited = client.put(f"/api/music/{track['id']}", json={"title": "Neşe", "mood": "neseli", "tempo": "hizli", "genre": "pop"}).json()
    assert edited["tempo"] == "hizli"

    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Kayık", "story_mode": "ai"}).json()["id"]
    write_stories()
    client.post(f"/api/videos/{vid}/approve-story")
    make_images()
    client.post(f"/api/videos/{vid}/approve-storyboard")
    write_stories()
    v = client.get(f"/api/videos/{vid}").json()
    assert "Gemini'ye ulaşılamadı" in v["music_brief"] and v["music_suggested"]["id"] is not None

    client.post(f"/api/videos/{vid}/music/approve", json={"track_id": track["id"]})
    assert client.get("/api/music").json()[0]["used_by"] >= 1
    client.delete(f"/api/music/{track['id']}")
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "muzik_bekliyor" and not v["music_approved"] and v["music_track"] is None


@pytest.mark.skipif(not (media.tool() and media.tool("ffprobe")), reason="FFmpeg yok")
def test_real_ffmpeg_pipeline(tmp_path: Path, monkeypatch):
    """Gerçek FFmpeg: iki kamera hareketli klip, geçiş, ses izi, müzik kısma ve gömülü altyazı."""
    monkeypatch.undo()  # fake_media'yı kaldır
    image = tmp_path / "scene.png"
    media.run(["-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=1", "-frames:v", "1", str(image)])
    music_file = tmp_path / "music.wav"
    media.run(["-f", "lavfi", "-i", "sine=frequency=330:duration=2", str(music_file)])
    line = tmp_path / "line.wav"
    write_wav(line, 1.2)

    slots = media.timeline([1.2, None])
    clips = []
    for n, (slot, motion) in enumerate(zip(slots, ("zoom_in", "pan_left"))):
        clip = tmp_path / f"clip{n}.mp4"
        media.render_still(image, clip, slot.clip, motion, 540, 960)
        assert media.probe_duration(clip) == pytest.approx(slot.clip, abs=0.05)
        clips.append(clip)
    total = slots[-1].start + slots[-1].length
    work = tmp_path / "work"
    work.mkdir()
    media.build_voice_track([(line, media.LEAD)], total, work / "voice.wav", work)
    words = [subtitles.Word("Merhaba", 0.3, 0.8), subtitles.Word("dünya!", 0.9, 1.4)]
    (work / "subs.ass").write_text(
        subtitles.ass_word_by_word(subtitles.cues(words, 3, 16, total), 540, 960, "tr"), encoding="utf-8"
    )
    out = tmp_path / "final.mp4"
    media.compose(media.Final(clips, [s.start for s in slots], total, work / "voice.wav", music_file, 0.25,
                              work / "subs.ass", out), work)
    assert media.probe_duration(out) == pytest.approx(total, abs=0.1)
    media.cover(image, tmp_path / "kapak.jpg", 540, 960)
    assert (tmp_path / "kapak.jpg").stat().st_size > 1000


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


def test_gpu_switch_releases_other_engine_once(monkeypatch):
    from app import gpu

    calls = []
    monkeypatch.setattr(gpu, "_holder", None)
    monkeypatch.setitem(gpu._releasers, "comfy", lambda: calls.append("comfy"))
    with gpu.use("voice"):
        pass
    with gpu.use("voice"):
        pass
    with gpu.use("comfy"):
        pass
    assert calls == ["comfy"]


def _load_handler():
    path = Path(__file__).resolve().parents[2] / "cloud" / "handler.py"
    spec = importlib.util.spec_from_file_location("runpod_handler", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _package(manifest: dict, extra: dict[str, bytes] | None = None) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return base64.b64encode(buf.getvalue()).decode()


def test_runpod_handler_rejects_bad_packages():
    handler = _load_handler()

    def first(job_input):
        return list(handler.handler({"input": job_input}))[0]

    assert "laptoba alınmadı" in first({})["message"]
    assert "laptoba alınmadı" in first({"package_b64": "bozuk"})["message"]
    assert "sürümü" in first({"package_b64": _package({"version": 1, "video_id": 7})})["message"]
    bad = _package({"version": 2, "task": "video"}, {"../disari.txt": b"x"})
    assert "geçersiz dosya" in first({"package_b64": bad})["message"]
    assert "Bilinmeyen" in first({"package_b64": _package({"version": 2, "task": "muzik"})})["message"]


def test_runpod_error_waits_for_child_logs(tmp_path: Path, monkeypatch):
    handler = _load_handler()
    finished = []

    def child(args, env=None):
        yield {"type": "progress", "stage": "klip", "progress": 0.5}
        yield {"type": "error", "message": "ComfyUI çöktü"}
        yield {"type": "error", "message": "İşçi süreci beklenmedik şekilde kapandı (kod 1)"}
        finished.append(True)

    monkeypatch.setattr(handler, "run_child", child)
    for task in (handler.video_task(tmp_path), handler.lora_task({}, tmp_path)):
        finished.clear()
        assert [i["type"] for i in task] == ["progress", "error"] and finished == [True]
    assert list(handler.video_task(tmp_path))[-1]["message"] == "ComfyUI çöktü"


def test_voice_cuda_libs_only_for_voice_process(tmp_path: Path, monkeypatch):
    lib = tmp_path / "venv" / "lib" / "python3.12" / "site-packages" / "nvidia" / "cudnn" / "lib"
    lib.mkdir(parents=True)
    monkeypatch.setattr(voice, "PYTHON", tmp_path / "venv" / "bin" / "python")
    monkeypatch.setattr(voice.os, "name", "posix")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/onceki")
    assert voice._env()["LD_LIBRARY_PATH"] == f"{lib}{os.pathsep}/onceki"
    monkeypatch.setattr(voice.os, "name", "nt")
    assert voice._env()["LD_LIBRARY_PATH"] == "/onceki"


def test_runpod_stream_parts_round_trip(tmp_path: Path, monkeypatch):
    handler = _load_handler()
    monkeypatch.setattr(handler, "CHUNK", 5)
    (tmp_path / "sahneler").mkdir()
    (tmp_path / "final.mp4").write_bytes(b"0123456789abcdef")
    (tmp_path / "sahneler" / "sahne_01.mp4").write_bytes(b"")
    files = {"final.mp4": tmp_path / "final.mp4", "sahneler/sahne_01.mp4": tmp_path / "sahneler" / "sahne_01.mp4"}
    items = list(handler.stream_files(files, {"duration_sec": 3.0}))
    assert [i["parts"] for i in items if i["type"] == "file"] == [4, 4, 4, 4, 1]
    assert items[-1] == {"type": "result", "duration_sec": 3.0, "files": {
        "final.mp4": {"parts": 4, "size": 16}, "sahneler/sahne_01.mp4": {"parts": 1, "size": 0}}}
    monkeypatch.setattr(cloud, "_credentials", lambda: ("abc123", "rk"))
    folder = tmp_path / "indir"
    monkeypatch.setattr(cloud, "request", lambda *a, **k: {"status": "IN_PROGRESS", "stream": [{"output": i} for i in items[:2]]})
    cloud.fetch_stream("j", folder)
    assert cloud.assemble(folder) is None
    rest = items[2:] + [{"type": "file", "name": "../kotu", "part": 0, "parts": 1, "data": ""}]
    monkeypatch.setattr(cloud, "request", lambda *a, **k: {"status": "COMPLETED", "stream": [{"output": i} for i in rest]})
    cloud.fetch_stream("j", folder)
    result, out = cloud.assemble(folder)
    assert out["final.mp4"].read_bytes() == b"0123456789abcdef" and out["sahneler/sahne_01.mp4"].read_bytes() == b""
    assert not (tmp_path / "kotu").exists() and result["duration_sec"] == 3.0


def fake_runpod_state(monkeypatch) -> dict:
    """RunPod REST taklidi. /stream öğeleri bir kere teslim edilir (RunPod gibi); items kuyruğa eklenir."""
    state = {"status": "IN_QUEUE", "cancel": 0, "runs": [], "items": [], "exec_ms": 3_600_000}

    def fake_runpod(method, url, key, body=None, timeout=90):
        assert key == "rk"
        if url.endswith("/run"):
            state["runs"].append(body)
            return {"id": f"job-{len(state['runs'])}", "status": "IN_QUEUE"}
        if "/cancel/" in url:
            state["cancel"] += 1
            return {"status": "CANCELLED"}
        if "/stream/" in url:
            items, state["items"] = state["items"], []
            extra = {"error": "GPU yok"} if state["status"] == "FAILED" else {}
            return {"status": state["status"], "stream": [{"output": i} for i in items], **extra}
        if "/status/" in url:
            return {"status": state["status"], "executionTime": state["exec_ms"]}
        raise AssertionError(url)

    monkeypatch.setattr(cloud, "request", fake_runpod)
    return state


def stream_items(tmp_path: Path, files: dict[str, bytes], meta: dict, monkeypatch) -> list[dict]:
    handler = _load_handler()
    monkeypatch.setattr(handler, "CHUNK", 3)
    paths = {}
    for name, data in files.items():
        path = tmp_path / "uretilen" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        paths[name] = path
    return list(handler.stream_files(paths, meta))


def manifest_of(body: dict) -> tuple[dict, list[str]]:
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(body["input"]["package_b64"]))) as archive:
        return json.loads(archive.read("manifest.json")), archive.namelist()


def test_cloud_job_stays_on_one_worker(tmp_path: Path, monkeypatch, fake_gemini):
    character = make_character("Bulut")
    wf = complete_workflow(character["id"], str(tmp_path))
    vid = ready_video(wf["id"], "Bulut ayısı")
    assert client.post(f"/api/videos/{vid}/cloud").status_code == 422

    client.put("/api/settings", json={"values": {
        "runpod_api_key": "rk",
        "runpod_endpoint_id": "abc123",
        "runpod_hourly_usd": "2",
        "usd_try": "10",
        "cloud_warn_tl": "1",
    }})
    state = fake_runpod_state(monkeypatch)
    sent = client.post(f"/api/videos/{vid}/cloud").json()
    assert sent["status"] == "buluta_gonderildi" and sent["worker"] == "runpod"
    assert sent["est_cost_tl"] > 0
    assert client.post(f"/api/videos/{vid}/start").status_code == 409

    real_limit = cloud.PACKAGE_LIMIT
    monkeypatch.setattr(cloud, "PACKAGE_LIMIT", 20)
    from sqlmodel import Session

    from app.models import Video

    with Session(engine) as session:
        with pytest.raises(cloud.CloudError, match="laptoba alınmadı"):
            cloud.build_package(session, session.get(Video, vid))
    monkeypatch.setattr(cloud, "PACKAGE_LIMIT", real_limit)

    worker.tick()
    assert client.get(f"/api/videos/{vid}").json()["status"] == "buluta_gonderildi"
    cloud.tick()
    queued = client.get(f"/api/videos/{vid}").json()
    assert queued["cloud_job_id"] == "job-1" and queued["status"] == "buluta_gonderildi"
    manifest, names = manifest_of(state["runs"][0])
    assert manifest["version"] == 2 and manifest["task"] == "video" and manifest["video_id"] == vid
    assert any(name.startswith("images/") for name in names) and any(name.startswith("refs/") for name in names)
    assert not any(name.startswith("loras/") for name in names)
    # Video istemleri gönderimden önce laptopta yazılır; Gemini anahtarı buluta gitmez.
    assert all(s["video_prompt"] for s in manifest["scenes"] if s["kind"] == "video")
    assert not any("key" in field or "token" in field for field in manifest)
    assert state["runs"][0]["policy"]["executionTimeout"] >= 30 * 60_000

    laptop = ready_video(wf["id"], "Laptop ayısı")
    assert client.post(f"/api/videos/{laptop}/start").json()["worker"] == "laptop"
    assert client.post(f"/api/videos/{laptop}/cloud").status_code == 409
    worker.tick()
    assert client.get(f"/api/videos/{vid}").json()["status"] == "buluta_gonderildi"
    client.post(f"/api/videos/{laptop}/cancel")

    items = stream_items(tmp_path, {
        "final.mp4": b"fake-mp4", "kapak.jpg": b"fake-jpg", "senaryo.txt": "Sahne".encode(),
        "baslik_aciklama.txt": b"Baslik", "altyazi.srt": b"1\n", "sahneler/sahne_01.mp4": b"klip",
        "ses/replik_01.wav": b"ses",
    }, {"duration_sec": 12.5}, monkeypatch)
    state["status"] = "IN_PROGRESS"
    state["items"] = [{"type": "progress", "stage": "klip", "progress": 0.5}, *items[:4]]
    cloud.tick()
    running = client.get(f"/api/videos/{vid}").json()
    assert running["status"] == "buluta_gonderildi" and running["stage"] == "klip" and running["progress"] == 0.525

    # Bitti ama bir parça henüz gelmedi: hata değil, sonraki yoklamada tamamlanır.
    state["status"] = "COMPLETED"
    state["items"] = items[4:-3] + items[-2:]
    cloud.tick()
    assert client.get(f"/api/videos/{vid}").json()["status"] == "buluta_gonderildi"
    state["items"] = [items[-3]]
    cloud.tick()
    done = client.get(f"/api/videos/{vid}").json()
    assert done["status"] == "tamamlandi" and done["worker"] == "runpod"
    assert done["actual_cost_tl"] == 20
    assert done["duration_sec"] == 12.5
    folder = Path(done["output_path"])
    assert (folder / "final.mp4").read_bytes() == b"fake-mp4"
    assert (folder / "sahneler" / "sahne_01.mp4").read_bytes() == b"klip"
    assert (folder / "ses" / "replik_01.wav").read_bytes() == b"ses"
    assert any(p.suffix == ".png" for p in (folder / "sahneler").iterdir())  # görseller laptoptan
    assert worker.AI_NOTICE["en"] in (folder / "baslik_aciklama.txt").read_text(encoding="utf-8")
    assert not cloud.staging_dir("job-1").exists()
    board = client.get("/api/dashboard").json()
    assert board["month_cloud_cost_tl"] == 20 and board["cloud_warn"] is True

    other = ready_video(wf["id"], "Yine bulut")
    assert client.post(f"/api/videos/{other}/cloud").status_code == 200
    state["status"] = "FAILED"
    cloud.tick()  # iş kimliğini alır
    cloud.tick()  # FAILED
    failed = client.get(f"/api/videos/{other}").json()
    assert failed["status"] == "hata" and failed["worker"] == "runpod" and "GPU yok" in failed["error"]
    resumed = client.post(f"/api/videos/{other}/resume").json()
    assert resumed["status"] == "buluta_gonderildi" and resumed["worker"] == "runpod" and resumed["cloud_job_id"] == ""
    state["status"] = "IN_QUEUE"
    cloud.tick()
    paused = client.post(f"/api/videos/{other}/pause").json()
    assert paused["status"] == "duraklatildi" and state["cancel"] == 1
    client.post(f"/api/videos/{other}/cancel")
    client.put("/api/settings", json={"clear": ["runpod_api_key"]})


def test_lora_trained_in_cloud_then_used_for_scenes(tmp_path: Path, monkeypatch, fake_gemini, fake_comfy):
    monkeypatch.setattr(comfy_process, "MODELS", tmp_path / "comfy_models")
    character = make_character("Loralı")
    cid = character["id"]
    assert character["lora_status"] == "" and character["lora_estimate"]["minutes"] > 0
    assert client.post(f"/api/characters/{cid}/lora").status_code == 422  # RunPod ayarı yok

    client.put("/api/settings", json={"values": {
        "runpod_api_key": "rk", "runpod_endpoint_id": "abc123", "runpod_hourly_usd": "2", "usd_try": "10",
    }})
    state = fake_runpod_state(monkeypatch)
    started = client.post(f"/api/characters/{cid}/lora").json()
    assert started["lora_status"] == "egitiliyor" and started["lora_trigger"] == f"vschar{cid}"
    assert client.post(f"/api/characters/{cid}/lora").status_code == 409

    cloud.tick()
    manifest, names = manifest_of(state["runs"][0])
    assert manifest["task"] == "lora" and manifest["trigger"] == f"vschar{cid}"
    assert manifest["caption"].startswith(f"vschar{cid}") and manifest["images"] and set(manifest["images"]) <= set(names)
    assert state["runs"][0]["policy"]["executionTimeout"] == cloud.LORA_TIMEOUT_MS
    state["status"] = "IN_PROGRESS"
    state["items"] = [{"type": "progress", "stage": "egitim", "progress": 0.4}]
    cloud.tick()
    assert client.get(f"/api/characters/{cid}").json()["lora_progress"] == 0.4

    state["status"] = "COMPLETED"
    state["items"] = stream_items(tmp_path, {"lora.safetensors": b"LORA-AGIRLIK"}, {"trigger": f"vschar{cid}"}, monkeypatch)
    cloud.tick()
    ready = client.get(f"/api/characters/{cid}").json()
    assert ready["lora_status"] == "hazir" and ready["lora_cost_tl"] == 20 and ready["lora_progress"] is None
    assert (UPLOAD_DIR / ready["lora_path"]).read_bytes() == b"LORA-AGIRLIK"
    assert client.get("/api/dashboard").json()["month_cloud_cost_tl"] >= 20

    # Hazır LoRA sahne görselinde IP-Adapter yerine kullanılır; tetik sözcüğü istemin başındadır.
    wf = complete_workflow(cid, str(tmp_path))
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Lora", "story_mode": "ai"}).json()["id"]
    write_stories()
    client.post(f"/api/videos/{vid}/approve-story")
    make_images()
    with_lora = [job for job in fake_comfy["renders"] if job.lora]
    assert with_lora and all(job.reference is None and job.prompt.startswith(f"vschar{cid}, ") for job in with_lora)
    installed = tmp_path / "comfy_models" / "loras" / with_lora[0].lora
    assert installed.read_bytes() == b"LORA-AGIRLIK"
    workflow = comfy.build_workflow(with_lora[0], None)
    assert workflow["char_lora"]["inputs"]["lora_name"] == with_lora[0].lora
    assert workflow["sample"]["inputs"]["model"] == ["char_lora", 0]

    cleared = client.delete(f"/api/characters/{cid}/lora").json()
    assert cleared["lora_status"] == "" and cleared["lora_path"] is None
    assert not (UPLOAD_DIR / ready["lora_path"]).exists()

    # Eğitim iptali uzaktaki işi durdurur; hata durumu kullanıcıya gösterilir.
    client.post(f"/api/characters/{cid}/lora")
    cloud.tick()
    canceled = client.delete(f"/api/characters/{cid}/lora").json()
    assert canceled["lora_status"] == "" and state["cancel"] == 1
    client.post(f"/api/characters/{cid}/lora")
    cloud.tick()
    state["status"] = "FAILED"
    cloud.tick()
    failed = client.get(f"/api/characters/{cid}").json()
    assert failed["lora_status"] == "hata" and "GPU yok" in failed["lora_error"]
    client.put("/api/settings", json={"clear": ["runpod_api_key"]})


def test_telegram_approves_only_story(tmp_path: Path, monkeypatch, fake_gemini):
    character = make_character("Tel")
    wf = complete_workflow(character["id"], str(tmp_path))
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Tel ayı", "story_mode": "ai"}).json()["id"]
    write_stories()
    assert client.get(f"/api/videos/{vid}").json()["status"] == "hikaye_onayi"
    client.put("/api/settings", json={"values": {"telegram_bot_token": "tok", "telegram_chat_id": "111"}})
    queue: list[dict] = []
    sent: list[dict] = []

    def fake_tg(token, method, payload=None):
        assert token == "tok"
        if method == "sendMessage":
            sent.append(payload)
            return {"ok": True, "result": {"message_id": 100 + len(sent)}}
        if method == "getUpdates":
            batch = list(queue)
            queue.clear()
            return {"ok": True, "result": batch}
        if method in ("answerCallbackQuery", "editMessageReplyMarkup"):
            return {"ok": True, "result": True}
        raise AssertionError(method)

    monkeypatch.setattr(telegram_bot, "call", fake_tg)
    queue.append({
        "update_id": 1,
        "callback_query": {
            "id": "cb-stranger",
            "data": f"a:{vid}",
            "message": {"message_id": 1, "chat": {"id": 999}},
        },
    })
    telegram_bot.tick()
    assert client.get(f"/api/videos/{vid}").json()["status"] == "hikaye_onayi"
    assert sent[0]["chat_id"] == "111" and "Hikaye onayı" in sent[0]["text"]
    assert "Storyboard" in sent[0]["text"]

    queue.append({
        "update_id": 2,
        "callback_query": {
            "id": "cb-ok",
            "data": f"a:{vid}",
            "message": {"message_id": 101, "chat": {"id": 111}},
        },
    })
    telegram_bot.tick()
    assert client.get(f"/api/videos/{vid}").json()["status"] == "gorsel_uretiliyor"
    client.post(f"/api/videos/{vid}/cancel")

    other = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Notlu", "story_mode": "ai"}).json()["id"]
    write_stories()
    message_id = 0
    for _ in range(40):
        telegram_bot.tick()
        message_id = client.get(f"/api/videos/{other}").json()["telegram_message_id"]
        if message_id:
            break
    assert message_id
    queue.append({
        "update_id": 3,
        "message": {
            "message_id": 50,
            "text": "sonu komik olsun",
            "chat": {"id": 111},
            "from": {"is_bot": False, "id": 1},
            "reply_to_message": {"message_id": message_id},
        },
    })
    telegram_bot.tick()
    noted = client.get(f"/api/videos/{other}").json()
    assert noted["status"] == "hikaye_yaziliyor" and noted["story_note"] == "sonu komik olsun"
    client.post(f"/api/videos/{other}/cancel")

    queue.append({"update_id": 4, "message": {"chat": {"id": 555, "first_name": "Ali"}, "text": "/start"}})
    peeked = client.post("/api/settings/telegram/discover").json()
    assert peeked["chats"] == [{"id": "555", "name": "Ali"}]
    client.put("/api/settings", json={"clear": ["telegram_bot_token"], "values": {"telegram_chat_id": ""}})


POWER_DEFAULTS = {
    "background_mode": "false",
    "heavy_apps": "blender.exe, Resolve.exe, Adobe Premiere Pro.exe, AfterFX.exe",
    "shutdown_when_done": "false",
    "stop_at_time": "",
    "thermal_break_every": "0",
    "thermal_break_minutes": "3",
}


@pytest.fixture
def power_settings():
    def apply(**values):
        client.put("/api/settings", json={"values": values})

    yield apply
    client.put("/api/settings", json={"values": POWER_DEFAULTS})


def started_video(tmp_path: Path, name: str) -> int:
    character = make_character(name)
    wf = complete_workflow(character["id"], str(tmp_path))
    vid = ready_video(wf["id"], f"{name} konusu")
    assert client.post(f"/api/videos/{vid}/start").json()["status"] == "kuyrukta"
    return vid


def test_interrupted_job_waits_for_user(tmp_path: Path, fake_gemini, fake_voice):
    vid = started_video(tmp_path, "Yarim")
    fake_voice["stop_after"] = 1
    worker.tick()
    assert client.get(f"/api/videos/{vid}").json()["status"] == "uretiliyor"

    worker.recover_interrupted()  # uygulama yeniden açıldı
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "yarim_kaldi" and v["status_label"] == "Yarım kaldı"
    assert client.get("/api/power").json()["interrupted"] == 1
    assert client.get("/api/dashboard").json()["interrupted"] == 1
    worker.tick()
    assert client.get(f"/api/videos/{vid}").json()["status"] == "yarim_kaldi"

    assert client.post("/api/videos/resume-interrupted").json() == {"resumed": 1}
    assert produce(vid)["status"] == "tamamlandi"
    lines = [s for s in client.get(f"/api/videos/{vid}").json()["scenes"] if s["line"]]
    second = [p["items"] for c, p in fake_voice["batches"] if c == "tts"][-1]
    assert [i["id"] for i in second] == [s["id"] for s in lines[1:]]  # biten replik yeniden seslendirilmedi


def test_thermal_break_after_video_clips(tmp_path: Path, fake_gemini, power_settings, monkeypatch):
    power_settings(thermal_break_every="1", thermal_break_minutes="2")
    now_s = [1000.0]
    monkeypatch.setattr(power, "clock", lambda: now_s[0])
    vid = started_video(tmp_path, "Isi")
    for _ in range(10):
        worker.tick()
        if power.status()["hold"]:
            break
    assert power.status()["hold"] == "isi"
    assert "soğuyor" in client.get("/api/power").json()["hold_text"]
    done = [s for s in client.get(f"/api/videos/{vid}").json()["scenes"] if s["status"] == "tamamlandi"]
    assert len([s for s in done if s["kind"] == "video"]) == 1
    assert worker.tick() is False
    workers = client.get("/api/dashboard").json()["workers"]
    assert next(w for w in workers if w["kind"] == "laptop")["status"] == "beklemede"

    now_s[0] += 121
    assert worker.tick() is True  # mola bitti
    power_settings(thermal_break_every="0")
    assert produce(vid)["status"] == "tamamlandi"


def test_kamera_clips_do_not_count_for_heat():
    settings = {"thermal_break_every": "1", "thermal_break_minutes": "2"}
    power.configure(settings)
    power.clip_done("kamera")
    assert power.hold(settings, True) == ""
    power.clip_done("video")
    assert power.hold(settings, True) == "isi"
    power.end_break()
    assert power.status()["hold"] == ""


def test_background_mode_pauses_for_fullscreen_and_heavy_apps(
    tmp_path: Path, fake_gemini, fake_power, power_settings, monkeypatch
):
    released = []
    monkeypatch.setattr(gpu, "release_all", lambda: released.append(1))
    power_settings(background_mode="true", heavy_apps="blender.exe", thermal_break_every="0")
    vid = started_video(tmp_path, "Oyun")
    worker.tick()  # ilk adım çalışır, iş üretimde

    fake_power["foreground"] = 3  # tam ekran oyun
    assert worker.tick() is False
    assert power.status()["hold"] == "oyun" and released == [1]
    assert worker.Job(vid).stopped() is True  # çalışan parça da kesilir
    worker.tick()
    assert released == [1]  # ekran kartı bir kere boşaltılır
    assert client.get(f"/api/videos/{vid}").json()["status"] == "uretiliyor"

    fake_power["foreground"] = 5
    fake_power["programs"] = {"blender.exe"}
    monkeypatch.setattr(power, "_apps_cache", (0.0, ""))
    assert worker.tick() is False and power.status()["hold"] == "oyun"
    assert "blender.exe" in power.status()["hold_text"]

    fake_power["programs"] = set()
    monkeypatch.setattr(power, "_apps_cache", (0.0, ""))
    assert produce(vid)["status"] == "tamamlandi"
    assert power.creationflags(0) == power.BELOW_NORMAL

    power_settings(background_mode="false")
    fake_power["foreground"] = 3
    worker.tick()
    assert power.status()["hold"] == "" and power.creationflags(0) == 0


def test_shutdown_when_queue_finishes(tmp_path: Path, fake_gemini, fake_power, power_settings):
    power_settings(shutdown_when_done="true", thermal_break_every="0")
    worker.tick()
    assert fake_power["commands"] == []  # bu oturumda iş yapılmadan kapanmaz

    vid = started_video(tmp_path, "Kapan")
    # 29 Ekim: sıradaki videonun görselleri üretim bitene kadar bekliyor (imaging.next_job); o an kuyruk boş
    # görünüp bilgisayar kapanıyordu, gece üretimi hiç başlamıyordu.
    from sqlmodel import Session

    from app.models import Video

    with Session(engine) as session:
        waiting = Video(workflow_id=session.get(Video, vid).workflow_id, status="gorsel_uretiliyor")
        session.add(waiting)
        session.commit()
        waiting_id = waiting.id
    assert produce(vid)["status"] == "tamamlandi"
    worker.tick()
    assert fake_power["commands"] == []  # sıradaki video görsel aşamasında
    with Session(engine) as session:
        session.delete(session.get(Video, waiting_id))
        session.commit()
    worker.tick()
    assert fake_power["commands"][0][:4] == ["shutdown", "/s", "/t", "60"]
    status = client.get("/api/power").json()
    assert status["shutdown_pending"] and status["shutdown_reason"] == "kuyruk bitti"
    worker.tick()
    assert len(fake_power["commands"]) == 1

    status = client.post("/api/power/cancel-shutdown").json()
    assert fake_power["commands"][-1] == ["shutdown", "/a"] and not status["shutdown_pending"]
    worker.tick()
    assert len(fake_power["commands"]) == 2


def test_stop_at_time_finishes_step_then_shuts_down(
    tmp_path: Path, fake_gemini, fake_power, power_settings, monkeypatch
):
    from datetime import datetime

    power_settings(stop_at_time="23:00", thermal_break_every="0")
    times = iter([datetime(2026, 10, 2, 23, 30), datetime(2026, 10, 2, 23, 31)])
    monkeypatch.setattr(power, "local_now", lambda: next(times))
    worker.tick()
    worker.tick()
    assert fake_power["commands"] == []  # uygulama saat geçtikten sonra açıldıysa tetiklenmez

    vid = started_video(tmp_path, "Saat")
    times = iter([datetime(2026, 10, 3, 22, 59), datetime(2026, 10, 3, 23, 0, 5), datetime(2026, 10, 3, 23, 0, 9)])
    monkeypatch.setattr(power, "local_now", lambda: next(times))
    assert worker.tick() is True  # 22:59: adım çalışır
    assert worker.tick() is False  # 23:00 geçti: yeni adım yok
    assert fake_power["commands"][0][:2] == ["shutdown", "/s"]
    assert power.status()["hold"] == "kapanis"
    assert client.get(f"/api/videos/{vid}").json()["status"] == "uretiliyor"
    assert worker.tick() is False and len(fake_power["commands"]) == 1

    client.post("/api/power/cancel-shutdown")
    assert fake_power["commands"][-1] == ["shutdown", "/a"]
    monkeypatch.setattr(power, "local_now", lambda: datetime(2026, 10, 3, 23, 1))
    assert produce(vid)["status"] == "tamamlandi"


def test_power_status_has_battery_fields():
    data = client.get("/api/power").json()
    assert {"on_battery", "percent", "hold", "shutdown_pending", "sleep_blocked", "laptop_active"} <= set(data)
    

def test_shot_mode_long_story_is_written_in_parts_with_teaser_and_shared_images(
    tmp_path: Path, fake_gemini, fake_comfy, fake_media, monkeypatch
):
    """Çekim çekim modu, 5 dk: 90 çekim bölüm bölüm yazılır, başa 3 çekimlik kanca eklenir; görseli paylaşan
    çekimler ayrıca çizilmez, kaynağın görseli kopyalanır; üretimde dudak yok, kutu altyazı ve rozet var."""
    character = make_character("Grace")
    wf = complete_workflow(
        character["id"], str(tmp_path), duration_sec=300, scene_mode="cekim", content_type="ingilizce",
        english_level="A2", subtitle_style="kutu", platform="youtube",
    )
    assert wf["missing"] == []
    client.put("/api/settings", json={"values": {"opening": "true"}})  # kanca varsayılanda kapalı
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Pudding", "story_mode": "ai"}).json()["id"]
    write_stories()
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "hikaye_onayi" and v["title"] == "Long Title"
    scenes = v["scenes"]
    # Kanca hariç konuşan ya da hareketi olan her çekim hareketli; kanca kamera hareketi.
    assert len(scenes) == 93 and all(s["kind"] == "kamera" for s in scenes[:3])
    body = scenes[3:]
    assert all(s["kind"] == "video" for s in body if s["line"] or s["motion"])
    assert sum(s["kind"] == "video" for s in scenes) == 48
    assert sum("Şimdi yazılacak" in c["prompt"] for c in fake_gemini) == 6
    assert "A2" in next(c for c in fake_gemini if "parts" in c["schema"]["properties"])["prompt"]
    # Kanca: 40-42. çekimler (başa eklenince 43-45. sıra) görsellerini kaynaktan alır.
    assert [s["tag"] for s in scenes[:3]] == ["LATER IN THIS EPISODE..."] * 3
    assert scenes[3]["tag"] == "EARLIER THAT DAY..." and scenes[3]["image_from"] == 0
    by_order = {s["order"]: s for s in scenes}
    for t in scenes[:3]:
        assert t["image_from"] and by_order[t["image_from"]]["image_from"] == 0
    assert scenes[4]["image_from"] == scenes[3]["order"]  # "onceki": önceki çekimin görseli

    client.post(f"/api/videos/{vid}/approve-story")
    make_images(200)
    v = client.get(f"/api/videos/{vid}").json()
    own = [s for s in v["scenes"] if not s["image_from"]]
    assert v["status"] == "storyboard_onayi", v["error"]
    assert len(fake_comfy["renders"]) == len(own) < len(v["scenes"])
    assert all(s["image_status"] == "hazir" and (UPLOAD_DIR / s["image_path"]).is_file() for s in v["scenes"])

    client.post(f"/api/videos/{vid}/approve-storyboard")
    client.post(f"/api/videos/{vid}/music", files={"file": ("m.wav", WAV, "audio/wav")})
    client.post(f"/api/videos/{vid}/start")
    rendered = []
    monkeypatch.setattr(cards, "installed", lambda: True)
    monkeypatch.setattr(cards, "render", lambda card, props, out: (rendered.append(card), out.parent.mkdir(
        parents=True, exist_ok=True), out.write_bytes(b"kart")))
    layouts = []
    monkeypatch.setattr(cards, "wrap", lambda final, out, layout, *a: (layouts.append(layout), out.write_bytes(b"kartli")))
    monkeypatch.setattr(media, "probe_duration", lambda p: 2.0)
    v = produce(vid, 200)
    assert v["status"] == "tamamlandi", v["error"]
    assert rendered == ["Acilis", "Kapanis"]  # yapay zeka hikayesinde kelime listesi yok
    final = fake_media["finals"][-1]
    assert v["duration_sec"] == pytest.approx(final.total + 4.0)
    # Sıra: kanca -> açılış kartı -> hikaye -> kapanış
    hook_end = final.starts[3]
    (hook, intro, story_part, outro), = layouts
    assert hook == (0.0, hook_end) and story_part == (hook_end, None)
    assert intro.name == "acilis.mp4" and outro.name == "kapanis.mp4"
    srt = (Path(v["output_path"]) / next(n for n in os.listdir(v["output_path"]) if n.endswith(".srt"))).read_text(
        encoding="utf-8")
    first = next(i for i, s in enumerate(v["scenes"]) if s["line"])
    starts = [float(t[2]) + 60 * int(t[1]) for t in (
        line.split(" --> ")[0].replace(",", ".").split(":") for line in srt.split("\n") if " --> " in line)]
    # kancadaki altyazı kaymaz; açılış kartından sonrakiler kart (2 sn) kadar kayar
    assert starts[0] == pytest.approx(final.starts[first] + media.LEAD, abs=0.01) and first < 3
    story_first = next(i for i, s in enumerate(v["scenes"]) if s["line"] and i >= 3)
    assert pytest.approx(final.starts[story_first] + media.LEAD + 2.0, abs=0.01) in starts
    assert fake_media.get("punches") and all(p[0][2] == 1.0 for p in fake_media["punches"])  # hızlı kesme
    assert all(s["lip_status"] == "" for s in v["scenes"])
    framings = fake_media["framings"]
    assert any(f.base > 1 for f in framings) and any(f.base == 1 for f in framings)
    final = fake_media["finals"][-1]
    ass = final.ass.read_text(encoding="utf-8")
    assert "A2 LEVEL" in ass and "LATER IN THIS EPISODE..." in ass and "Style: Tag" in ass
    assert sum(final.cuts) >= len(final.cuts) - 2  # aynı mekânda hep düz kesme


def test_regenerating_a_shared_shot_gives_it_its_own_image(tmp_path: Path, fake_gemini, fake_comfy):
    character = make_character("Ethan")
    wf = complete_workflow(character["id"], str(tmp_path), duration_sec=60, scene_mode="cekim")
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Park", "story_mode": "ai"}).json()["id"]
    write_stories()
    client.post(f"/api/videos/{vid}/approve-story")
    make_images(100)
    v = client.get(f"/api/videos/{vid}").json()
    shared = next(s for s in v["scenes"] if s["image_from"])
    client.post(f"/api/videos/{vid}/scenes/{shared['id']}/regenerate", json={})
    make_images(20)
    v = client.get(f"/api/videos/{vid}").json()
    again = next(s for s in v["scenes"] if s["id"] == shared["id"])
    assert again["image_from"] == 0 and again["image_status"] == "hazir" and again["image_prompt"]


def test_flux_workflow_chains_one_reference_per_character():
    job = comfy.ImageJob("p", "", 1344, 768, 5, model="flux", references=[Path("a.png"), Path("b.png")],
                         out_width=1344, out_height=756)
    flow = comfy.build_flux_workflow(job, ["a.png", "b.png"])
    assert flow["ref1"]["inputs"]["conditioning"] == ["ref0", 0]
    assert flow["multi"]["inputs"]["reference_latents_method"] == "offset"
    assert flow["sample"]["inputs"]["steps"] == 6 and flow["fit"]["inputs"]["height"] == 756
    for node in flow.values():
        for value in node["inputs"].values():
            if isinstance(value, list):
                assert value[0] in flow
    single = comfy.build_flux_workflow(comfy.ImageJob("p", "", 768, 1344, 5, model="flux"), ["a.png"])
    assert "multi" not in single and single["guidance"]["inputs"]["conditioning"] == ["ref0", 0]
    text, regions = imaging.scene_prompt("3d", "they wave", "kitchen", [(1, "a boy"), (2, "a girl")], "flux")
    assert "reference image 2" in text and json.loads(regions) == [{"character_id": 1}, {"character_id": 2}]
    # Köpek iki kez çiziliyordu: kaç karakter olduğu ve kopya olmadığı açıkça söylenir.
    assert "exactly 2 main characters" in text and "only once" in text
    assert "Bright, colorful" in text and "no other people" in text  # mutfak: 2 Kasım, ev içinde yabancı yok
    one, _ = imaging.scene_prompt("3d", "it runs", "room", [(1, "a puppy")], "flux")
    assert "exactly 1 main character" in one


def test_character_named_in_description_gets_a_reference():
    # "Emma smiles at Sam": Gemini yalnız Emma'yı seçmişti, Sam referanssız rastgele bir adam çizildi.
    names = ["Sam", "Emma", "Max"]
    assert imaging.visible_names(["Emma"], "Front close-up: Emma smiles kindly at Sam.", names) == ["Emma", "Sam"]
    assert imaging.visible_names(["Max"], "Max hugs Muffin", names) == ["Max"]
    assert imaging.visible_names([], "The sun sets over Samsonville", names) == []


def test_box_subtitles_chunks_and_framing():
    from app import subtitles as st

    words = [st.Word("Hello", 0.2, 0.5), st.Word("there!", 0.6, 1.0)]
    ass = st.ass_box([st.Cue(0.2, 1.5, words)], 1920, 1080, "#112233", "A2 LEVEL",
                     [st.Overlay(0, 2, "LATER IN THIS EPISODE...")], 10)
    assert "&H00332211" in ass and "HELLO THERE!" in ass and ",Badge,,0,0,0,,A2 LEVEL" in ass
    assert st.ass_color("bozuk").startswith("&H00")
    assert media.chunk_bounds(70, [False] + [i % 5 != 0 for i in range(1, 70)]) == [0, 29, 59, 70]
    assert media.chunk_bounds(10, [False] * 10) == [0, 10]
    assert media.framing_for("yakin", 0.8).base > media.framing_for("orta", 0.8).base > 1
    assert media.framing_for("genis", 0.8) == media.WIDE
    assert media.scene_cuts(["", ""], hard=True) == [False, True]
    assert media.scene_cuts(["park", "ev"], hard=True) == [False, True]  # çekim modunda mekân değişse de düz kesme


def test_fast_cut_plan_and_render(tmp_path: Path):
    plan = media.punch_plan(5.4, 1.8, media.PUNCH_WIDE, 0)
    assert [p[2] for p in plan] == [1.0, 1.4, 1.2] and plan[0][0] == 0 and plan[-1][1] == 5.4
    assert [p[2] for p in media.punch_plan(5.4, 1.8, media.PUNCH_WIDE, 1)] == [1.0, 1.2, 1.4]
    assert media.punch_plan(2.0, 1.8, media.PUNCH_WIDE, 0) == [(0.0, 2.0, 1.0)]  # kısa klip bölünmez
    assert media.punch_plan(5.0, 0, media.PUNCH_WIDE, 0) == [(0.0, 5.0, 1.0)]  # kapalı
    if not media.tool():
        pytest.skip("ffmpeg yok")
    clip = tmp_path / "c.mp4"
    media.run(["-f", "lavfi", "-i", "testsrc=size=320x180:rate=24", "-t", "4", "-pix_fmt", "yuv420p", str(clip)])
    out = tmp_path / "k" / "c.mp4"
    REAL_PUNCH_CUTS(clip, out, media.punch_plan(4.0, 1.8, media.PUNCH_WIDE, 0), 0.3, 0.34, 320, 180, tmp_path / "k")
    assert abs(media.probe_duration(out) - 4.0) < 0.1


def test_editing_shot_story_keeps_image_links_by_scene_id(tmp_path: Path, fake_gemini):
    character = make_character("Maya")
    wf = complete_workflow(character["id"], str(tmp_path), duration_sec=60, scene_mode="cekim")
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Okul", "story_mode": "ai"}).json()["id"]
    write_stories()
    scenes = client.get(f"/api/videos/{vid}").json()["scenes"]
    assert scenes[1]["image_from"] == 1 and scenes[1]["shot"]
    keys = ("id", "setting", "description", "speaker_character_id", "line", "emotion", "camera", "kind",
            "image_from", "shot", "tag")
    draft = [{k: s[k] for k in keys} for s in scenes]
    # İlk iki sahnenin yeri değişir, üçüncü silinir: 2. sahne hâlâ eski 1. sahnenin görselini kullanmalı.
    edited = [draft[1], draft[0], *draft[3:]]
    v = client.put(f"/api/videos/{vid}/story", json={"title": "T", "story_summary": "", "scenes": edited}).json()
    new = v["scenes"]
    assert new[0]["image_from"] == 2 and new[1]["image_from"] == 0  # eski kaynak artık 2. sırada
    assert new[0]["shot"] == scenes[1]["shot"]
    # Kaynağı silinen çekim kendi görseline döner.
    without_source = [d for d in draft if d["id"] != scenes[0]["id"]]
    v = client.put(f"/api/videos/{vid}/story", json={"title": "T", "story_summary": "", "scenes": [
        {**d, "id": s["id"]} for d, s in zip(without_source, v["scenes"])]}).json()
    assert all(s["image_from"] == 0 or s["image_from"] <= len(v["scenes"]) for s in v["scenes"])


def test_gemini_skips_model_whose_daily_quota_is_gone(monkeypatch):
    calls = []

    class R:
        def __init__(self, code, body):
            self.status_code, self._body, self.text = code, body, ""

        def json(self):
            return self._body

    def post(url, **kw):
        calls.append(url.split("/models/")[1].split(":")[0])
        if "flash-x" in url:
            return R(429, {"error": {"message": "Quota exceeded, limit: 20. Please retry in 19h25m45.0s."}})
        return R(200, {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]})

    monkeypatch.setattr(gemini.httpx, "post", post)
    monkeypatch.setattr(gemini, "sleep", lambda s: None)
    monkeypatch.setattr(gemini, "_exhausted", {})
    assert gemini.generate_json("k", ["flash-x", "lite"], "s", "p", {}) == ({"ok": True}, "lite")
    assert calls == ["flash-x", "lite"]  # kota bitince aynı model yeniden denenmez
    gemini.generate_json("k", ["flash-x", "lite"], "s", "p", {})
    assert calls[2:] == ["lite"]  # sonraki isteklerde doğrudan yedek
    with pytest.raises(gemini.GeminiError, match="kotası doldu"):
        gemini.generate_json("k", ["flash-x"], "s", "p", {})


def test_omniroute_first_then_direct_gemini(monkeypatch):
    settings = {"gemini_api_key": "k", "gemini_model": "lite", "gemini_fallback_model": "flash",
                "llm_provider": "omniroute", "omniroute_url": "http://127.0.0.1:20128/v1/", "omniroute_api_key": "",
                "omniroute_models": "gemini/lite, groq/llama"}
    key, models = gemini.credentials(settings)
    assert key == "k" and [str(m) for m in models] == ["omniroute:gemini/lite", "omniroute:groq/llama", "lite", "flash"]
    assert models[0].url == "http://127.0.0.1:20128/v1"
    assert gemini.credentials({**settings, "llm_provider": "gemini"})[1] == ["lite", "flash"]

    calls: list[tuple] = []

    def post(url, **kw):
        calls.append((url, kw["json"].get("model"), kw.get("headers")))
        if url.endswith("/chat/completions"):
            if kw["json"]["model"] == "gemini/lite":
                raise httpx.ConnectError("kapalı")
            assert kw["json"]["response_format"]["json_schema"]["schema"] == {"type": "object"}
            assert kw["json"]["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
            return httpx.Response(200, json={"choices": [{"message": {"content": '```json\n{"ok": 1}\n```'}}]})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"ok": 2}'}]}}]})

    monkeypatch.setattr(gemini.httpx, "post", post)
    monkeypatch.setattr(gemini, "sleep", lambda s: None)
    assert gemini.generate_json(key, models, "s", "p", {"type": "object"}, images=[b"jpg"]) == ({"ok": 1}, "omniroute:groq/llama")
    assert [c[1] for c in calls] == ["gemini/lite", "groq/llama"] and calls[1][2] == {}

    # OmniRoute yanıt veremezse doğrudan Gemini; anahtar yokken yalnız OmniRoute denenir.
    monkeypatch.setattr(gemini.httpx, "post", lambda url, **kw: post(url, **kw) if "/models/" in url
                        else httpx.Response(500, json={"error": {"message": "hepsi düştü"}}))
    assert gemini.generate_json(key, models, "s", "p", {}) == ({"ok": 2}, "lite")
    assert gemini.available("", models) and not gemini.available("", ["lite"])
    with pytest.raises(gemini.GeminiError, match="hepsi düştü"):
        gemini.generate_json("", models, "s", "p", {})


def test_scenario_checker_counts_close_ups_back_angles_and_rich_settings():
    from app import scenario

    rich = "sunny park, afternoon, pink balloons, families on the grass"

    def shot(shot_size="medium", image="same", angle="", setting=rich):
        return {"setting": setting, "speaker": "Max", "line": "Wow! Wow!", "emotion": "shocked",
                "image": image, "shot": shot_size, "angle": angle}

    # 1-10: 3 yakın + omuz üstü yeni görsel -> sorun yok. 11-20: yakın az, "same" çekimdeki açı sayılmaz.
    good_block = [shot("close", "new", "over_shoulder"), shot("close"), shot("close")] + [shot()] * 7
    weak_block = [shot("close", "new", "front"), shot(angle="back")] + [shot()] * 8
    problems = "\n".join(scenario.check(json.dumps({"shots": good_block + weak_block + [shot()] * 5}), 0)["problems"])
    assert 'Shots 11-20: fewer than 3 "close"' in problems and "Shots 11-20: no new image" in problems
    assert "1-10" not in problems and "21-" not in problems and "Settings need" not in problems

    thin = "\n".join(scenario.check(json.dumps({"shots": [shot(setting="pumpkin patch, autumn")]}), 0)["problems"])
    assert "Settings need at least 4" in thin and "pumpkin patch, autumn" in thin


def test_scenario_checker_flags_style_problems():
    from app import scenario

    shots = [{"n": 1, "setting": "kitchen", "speaker": "Max", "line": "Too long! Too long!", "emotion": "worried",
              "image": "new", "description": "Max waits."}]
    shots += [{"n": n, "setting": "Kitchen", "speaker": "Emma", "line": "We will now go to the big store together today",
               "emotion": "calm", "image": "same", "description": "Emma, Sam and Max sit."} for n in range(2, 15)]
    text = json.dumps({"vocabulary": [{"word": "store"}, {"word": "backpack"}], "shots": shots})
    problems = scenario.check(text, 40)["problems"]
    joined = "\n".join(problems)
    assert "Çekim sayısı 14" in joined and "Shot 2: line has 10 words" in joined
    assert "Shot 2: 3 named characters" in joined and "Shots 2-13: 12 shots in a row" in joined
    assert 'Shot 5: more than 3 "same"' in joined and '"backpack" is used 0 times' in joined
    assert '"store" is used' not in joined and "kitchen / Kitchen" not in joined and "Kitchen / kitchen" in joined
    nine = [{"setting": "park", "speaker": "Max", "line": "Wow! Wow!", "image": "new"}]
    assert not any("Çekim sayısı" in p for p in scenario.check(json.dumps({"shots": nine * 10}), 9)["problems"])
    assert any("Çekim sayısı 12" in p for p in scenario.check(json.dumps({"shots": nine * 12}), 9)["problems"])
    good = json.dumps({"shots": [{"setting": "park, afternoon, balloons, flower beds", "speaker": "Max",
                                  "line": "Wow! Wow!", "image": "new"}]})
    assert scenario.check(good, 1) == {"problems": [], "fix_prompt": ""}
    assert scenario._thumbnail({"youtube": {"thumbnail_text": "What happened to Max?"}}) == "WHAT HAPPENED TO MAX?"
    bad = scenario.check("{bozuk", 0)
    assert "geçerli JSON değil" in bad["problems"][0] and bad["fix_prompt"].startswith("The script checker")


def test_ltx23_makes_all_moving_shots_in_one_batch_with_their_voices(tmp_path: Path, monkeypatch, fake_gemini,
                                                                      fake_comfy, fake_media):
    emma, ellie = make_character("Emma"), make_character("Ellie")
    wf = complete_workflow(
        emma["id"], str(tmp_path), duration_sec=30, scene_mode="cekim", content_type="ingilizce",
        narrator_mode="yok", character_ids=[emma["id"], ellie["id"]],
    )
    shots = [
        {"n": n, "setting": "park", "speaker": ["Emma", "Ellie", "none", "Emma"][n - 1],
         "line": ["Wow! Wow!", "My ball!", "", "Good job!"][n - 1], "description": "They play.",
         "motion": "" if n == 2 else "waves", "emotion": "happy", "image": "new", "shot": "wide"}
        for n in range(1, 5)
    ]
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "story_mode": "senaryo",
                                           "manual_story": json.dumps({"title": "Park", "shots": shots})}).json()["id"]
    write_stories()
    client.post(f"/api/videos/{vid}/approve-story")
    make_images(100)
    client.post(f"/api/videos/{vid}/approve-storyboard")
    client.post(f"/api/videos/{vid}/music", files={"file": ("m.wav", WAV, "audio/wav")})
    client.put("/api/settings", json={"values": {"video_model": "ltx23"}})
    batches = []

    def fake_run(items, tmp_dir, on_result, should_stop=lambda: False):
        batches.append(items)
        for item in items:
            Path(item["out"]).parent.mkdir(parents=True, exist_ok=True)
            Path(item["out"]).write_bytes(b"ltx")
            on_result({"id": item["id"], "ok": True})

    monkeypatch.setattr(ltx_gen, "installed", lambda: True)
    monkeypatch.setattr(ltx_gen, "run", fake_run)
    monkeypatch.setattr(ltx_gen, "padded_voice", lambda audio, seconds, out: out)
    monkeypatch.setattr(media, "fit_clip", lambda segments, out, *a, **k: out.write_bytes(segments[0].read_bytes()))
    started = client.post(f"/api/videos/{vid}/start")
    assert started.status_code == 200, started.text
    v = produce(vid, 100)
    assert v["status"] == "tamamlandi", v["error"]
    assert len(batches) == 1  # model bir kez yüklenir
    items = batches[0]
    moving = [s for s in v["scenes"] if s["kind"] == "video"]
    assert len(items) == len(moving) >= 2
    by_id = {s["id"]: s for s in v["scenes"]}
    for item in items:
        line = by_id[item["id"]]["line"]
        assert bool(item["audio"]) == bool(line)  # konuşan çekime kendi sesi, sessize ses yok
        assert item["prompt"].endswith(f'says: "{line}"') if line else "says" not in item["prompt"]
        assert "One continuous shot, no cuts." in item["prompt"]  # LTX-2.3 kendi içinde kesme yapmasın
    assert all(s["clip_path"] and s["lip_status"] == "" for s in v["scenes"])
    assert video_gen.prompt_system("ltx23").count("LTX-2.3") and "talks the whole time" in video_gen.prompt_system("ltx23")
    assert "no new objects" in video_gen.prompt_system("ltx23") and "walking a few steps" not in video_gen.prompt_system("ltx23")


def test_ltx_restarts_engine_after_gpu_fault_and_finishes_remaining_clips(tmp_path: Path, monkeypatch):
    # 28 Ekim: 138. klipte CUDA "illegal memory access"; bozulan süreç kalan 42 klibi de düşürdü.
    cuda = "CUDA error: an illegal memory access was encountered"
    calls, results = [], []

    def run_batch(command, payload, on_result, should_stop=lambda: False, **kwargs):
        ids = [item["id"] for item in payload["items"]]
        calls.append(ids)
        for i in ids:
            if len(calls) == 1 and i == 3:
                on_result({"id": i, "ok": False, "error": cuda})
                break  # runner GPU hatasında durur
            if i == 5:
                on_result({"id": i, "ok": False, "error": "çıktı yok"})  # sıradan hata: yeniden denenmez
            elif not (len(calls) == 1 and i > 3):
                on_result({"id": i, "ok": True})

    monkeypatch.setattr(ltx_gen, "installed", lambda: True)
    monkeypatch.setattr(comfy_process, "stop", lambda: None)
    monkeypatch.setattr(voice, "run_batch", run_batch)
    items = [{"id": i} for i in range(1, 7)]
    REAL_LTX_RUN(items, tmp_path, results.append)
    assert calls == [[1, 2, 3, 4, 5, 6], [3, 4, 5, 6]]
    assert sorted((r["id"], r["ok"]) for r in results) == [(1, True), (2, True), (3, True), (4, True), (5, False), (6, True)]

    # Hata hiç geçmezse sonsuz döngü yok: birkaç denemeden sonra kalan klipler hata olarak bildirilir.
    calls.clear(), results.clear()
    monkeypatch.setattr(voice, "run_batch", lambda c, p, on_result, *a, **k: (
        calls.append(1), on_result({"id": p["items"][0]["id"], "ok": False, "error": cuda})))
    REAL_LTX_RUN([{"id": 1}, {"id": 2}], tmp_path, results.append)
    assert len(calls) == ltx_gen.GPU_RESTARTS + 1
    assert sorted(r["id"] for r in results if not r["ok"]) == [1, 2] and all(cuda in r["error"] for r in results)

    # Süreç çökerse (bitti satırı gelmeden) de yeniden başlatılır.
    calls.clear(), results.clear()

    def crash_once(command, payload, on_result, *a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise voice.VoiceError("LTX motoru beklenmedik şekilde kapandı (kod 3)")
        for item in payload["items"]:
            on_result({"id": item["id"], "ok": True})

    monkeypatch.setattr(voice, "run_batch", crash_once)
    REAL_LTX_RUN([{"id": 1}], tmp_path, results.append)
    assert len(calls) == 2 and results == [{"id": 1, "ok": True}]


def test_ltx_runner_stops_after_gpu_fault():
    import importlib.util

    spec = importlib.util.spec_from_file_location("ltx_runner", Path(__file__).parents[1] / "sidecar" / "ltx_runner.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    assert runner.gpu_fault("CUDA error: an illegal memory access was encountered")
    assert runner.gpu_fault("CUDA out of memory. Tried to allocate 2.00 GiB")
    assert not runner.gpu_fault("çıktı yok")


def test_scenario_import_skips_gemini(tmp_path: Path, monkeypatch):
    from sqlmodel import Session

    from app.models import Video

    monkeypatch.setattr(gemini, "generate_json", lambda *a, **k: pytest.fail("hazır senaryoda Gemini çağrılmamalı"))
    emma, ellie = make_character("Emma"), make_character("Ellie")
    wf = complete_workflow(
        emma["id"], str(tmp_path), duration_sec=60, scene_mode="cekim", content_type="ingilizce",
        narrator_mode="yok", character_ids=[emma["id"], ellie["id"]],
    )
    shots = [
        {"n": n, "setting": "park, morning", "speaker": "Emma" if n % 2 else "Ellie", "line": f"Line {n}.",
         "description": "Emma and Ellie talk.", "motion": "waves" if n != 3 else "", "emotion": "happy",
         "image": "new" if n in (1, 4) else "same", "shot": ["wide", "medium", "close"][n % 3]}
        for n in range(1, 7)
    ]
    shots[5].update(speaker="none", line="Woof!")
    script = {
        "title": "A Day in the Park", "summary": "Parkta bir gün.", "teaser": [4, 5, 6],
        "vocabulary": [{"word": "bench", "meaning_tr": "bank", "example": "Sit on the bench."}],
        "youtube": {"title": "Learn English | A Day in the Park", "description": "A slow story.", "tags": ["slow english"]},
        "shots": shots,
    }
    post = lambda text: client.post(  # noqa: E731
        "/api/videos", json={"workflow_id": wf["id"], "topic": "", "story_mode": "senaryo", "manual_story": text}
    )
    assert post("{ bozuk").status_code == 400
    bad = json.loads(json.dumps(script))
    bad["shots"][1]["speaker"] = "Bob"
    assert "Bob" in post(json.dumps(bad)).json()["detail"]

    client.put("/api/settings", json={"values": {"opening": "true"}})  # kanca varsayılanda kapalı
    vid = post("İşte senaryo:\n```json\n" + json.dumps(script) + "\n```").json()["id"]
    write_stories()
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "hikaye_onayi" and v["story_model"] == "hazır senaryo"
    assert v["topic"] == v["title"] == "A Day in the Park"
    scenes = v["scenes"]
    assert len(scenes) == 9 and scenes[0]["tag"] == "LATER IN THIS EPISODE..." and scenes[3]["tag"] == "EARLIER THAT DAY..."
    body = scenes[3:]
    assert [s["shot"] for s in body] == ["orta", "yakin", "genis", "orta", "yakin", "genis"]
    assert [s["image_from"] for s in body] == [0, 4, 4, 0, 7, 7]
    assert body[0]["motion"] == "waves" and body[2]["motion"] == ""
    assert body[5]["speaker_character_id"] is None and body[5]["line"] == ""
    assert body[0]["speaker_character_id"] == emma["id"] and body[1]["speaker_character_id"] == ellie["id"]
    with Session(engine) as session:
        video = session.get(Video, vid)
        publish = video.publish_text
        # Hazır senaryo da geçerli bir hikaye modu; yoksa "Üretimi başlat" "Hikaye modu" eksik der.
        assert "story_mode" not in {m["field"] for m in validation.video_missing(session, video)}
    assert publish.startswith("Learn English | A Day in the Park") and "✅ bench – Sit on the bench." in publish

    # Kanca kapalıyken video doğrudan hikayeyle başlar.
    client.put("/api/settings", json={"values": {"opening": "false"}})
    vid = post(json.dumps(script)).json()["id"]
    write_stories()
    scenes = client.get(f"/api/videos/{vid}").json()["scenes"]
    assert len(scenes) == 6 and not any(s["tag"] for s in scenes)


def test_scenario_same_image_needs_the_speaker_in_frame():
    # 27 Ekim denemesi: Emma'nın repliği "same" ile Ellie'nin tek başına görseline düştü, Emma hiç görünmedi.
    from app import scenario

    def shot(speaker, desc, image):
        return {"speaker": speaker, "line": "Hi!" if speaker != "none" else "", "description": desc, "image": image}

    shots = [shot("Ellie", "Ellie runs to the puddle.", "new"), shot("Emma", "Emma hurries after her.", "same"),
             shot("Ellie", "Ellie laughs.", "same"), shot("none", "Muffin jumps.", "same"),
             shot("Emma", "Emma and Ellie laugh.", "new"), shot("Ellie", "Ellie giggles.", "same")]
    scenes = scenario.parse(json.dumps({"shots": shots}), {"Emma": 1, "Ellie": 2})["scenes"]
    assert [s["image"] for s in scenes] == ["yeni", "yeni", "yeni", "onceki", "yeni", "onceki"]


def test_image_check_redraws_bad_images_and_warns_when_still_bad(tmp_path: Path, fake_gemini, fake_comfy, fake_image_check):
    # 27 Ekim: köpek iki kez çizildi. Denetim hatayı bulunca sahne başka tohumla yeniden çizilir (en çok 2 kez);
    # üçüncüsü de hatalıysa görsel uyarıyla kabul edilir. Denetlenemeyen görsel üretimi durdurmaz.
    character = make_character()
    wf = complete_workflow(character["id"], str(tmp_path))
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Köpek", "story_mode": "ai"}).json()["id"]
    write_stories()
    client.post(f"/api/videos/{vid}/approve-story")
    bad = (False, "Muffin iki kez çizilmiş.")
    fake_image_check["verdicts"] = [bad, bad, bad, (None, "Otomatik kontrol yapılamadı"), (True, "")]
    make_images()
    first, second, third = client.get(f"/api/videos/{vid}").json()["scenes"]
    assert len(fake_comfy["renders"]) == 5
    assert len({job.seed for job in fake_comfy["renders"][:3]}) == 3  # her denemede yeni tohum
    assert first["image_status"] == "hazir" and first["image_check"] == "uyari" and first["image_tries"] == 2
    assert first["image_note"] == "Muffin iki kez çizilmiş."
    assert second["image_check"] == "kontrolsuz" and third["image_check"] == "tamam"
    assert fake_image_check["calls"][0]["refs"] == ["Ada"]

    v = client.post(f"/api/videos/{vid}/scenes/{first['id']}/regenerate", json={}).json()
    assert v["scenes"][0]["image_check"] == "" and v["scenes"][0]["image_tries"] == 0
    make_images()
    assert client.get(f"/api/videos/{vid}").json()["scenes"][0]["image_check"] == "tamam"


def test_side_and_back_views_are_drawn_from_front_photo_and_used_by_angle(monkeypatch, fake_comfy):
    # Yandan/arkadan çekimde ön fotoğrafla model karakteri yine önden çiziyordu: her karaktere yan/arka
    # görünüm (ön fotoğraftan FLUX Kontext), sahnede açıya uyan seçilir; yoksa ön fotoğraf.
    from sqlmodel import Session

    from app.models import Scene

    monkeypatch.setattr(imaging, "current_image_model", lambda: "flux")
    c = make_character("Sam")
    c = client.post(f"/api/characters/{c['id']}/candidates", json={"view": "side", "count": 3}).json()
    assert [k["view"] for k in c["candidates"]] == ["side"] * 3
    make_images()
    job = fake_comfy["renders"][-1]
    assert job.model == "flux" and len(job.references) == 1 and "in full profile" in job.prompt
    c = client.get(f"/api/characters/{c['id']}").json()
    first, second = c["candidates"][0]["id"], c["candidates"][1]["id"]
    client.post(f"/api/characters/{c['id']}/candidates/{first}/choose")
    c = client.post(f"/api/characters/{c['id']}/candidates/{second}/choose").json()
    assert sorted(i["view"] for i in c["images"]) == ["front", "side"]  # yan fotoğraf tek kalır
    c = client.post(f"/api/characters/{c['id']}/candidates", json={"view": "back", "count": 1}).json()
    assert [k["view"] for k in c["candidates"]] == ["side", "side", "side", "back"]  # başka açının adayları kalır

    front = next(i["path"] for i in c["images"] if i["view"] == "front")
    side = next(i["path"] for i in c["images"] if i["view"] == "side")
    with Session(engine) as session:
        assert imaging._reference(session, c["id"], "side").name == Path(side).name
        assert imaging._reference(session, c["id"], "back").name == Path(front).name  # arka yok: ön
        scene = Scene(video_id=0, order=1, camera="orta plan · yandan", ref_character_id=c["id"], image_seed=1)
        assert imaging.flux_job(session, scene, "p", "16:9").references[0].name == Path(side).name
        scene.camera = "orta plan"
        assert imaging.flux_job(session, scene, "p", "16:9").references[0].name == Path(front).name
    assert imaging.ref_view("over_shoulder", faces_camera=False) == "back"
    assert imaging.ref_view("over_shoulder", faces_camera=True) == "front"
    assert imaging.ref_view("pov", faces_camera=True) == "front"

    monkeypatch.setattr(imaging, "current_image_model", lambda: "sdxl")
    no_front = client.post("/api/characters", json={"name": "Yeni", "description": "x"}).json()
    assert client.post(f"/api/characters/{no_front['id']}/candidates", json={"view": "back"}).status_code == 400


def test_images_of_the_next_video_wait_while_another_video_is_produced():
    # 29 Ekim: iki video kuyruktayken B'nin görselleri A'nın LTX klipleri arasına giriyor, her geçişte FLUX ve LTX
    # modelleri yeniden yükleniyordu. Bir video üretilirken diğerinin görselleri bekler; aday fotoğraf beklemez.
    from sqlmodel import Session, select

    from app.models import CharacterCandidate, Scene, Video, Workflow

    with Session(engine) as session:
        wf = Workflow(name="sira")
        session.add(wf)
        session.commit()
        producing = Video(workflow_id=wf.id, status="uretiliyor", worker="laptop")
        drawing = Video(workflow_id=wf.id, status="gorsel_uretiliyor")
        session.add_all([producing, drawing])
        session.commit()
        scene = Scene(video_id=drawing.id, order=1, image_prompt="p", image_status="bekliyor")
        session.add(scene)
        session.commit()
        for old in session.exec(select(CharacterCandidate).where(CharacterCandidate.status == "bekliyor")):
            session.delete(old)  # başka testlerden kalan adaylar
        session.commit()
        assert imaging.next_job(session) is None
        cand = CharacterCandidate(character_id=1, style="3d", seed=1)
        session.add(cand)
        session.commit()
        assert imaging.next_job(session) == ("candidate", cand.id)
        session.delete(cand)
        producing.status = "tamamlandi"
        session.add(producing)
        session.commit()
        assert imaging.next_job(session) == ("scene", scene.id)
        for row in (scene, drawing, producing, wf):
            session.delete(row)
        session.commit()


def test_images_follow_video_order_not_last_update():
    # 29 Ekim: Etsy videosunun iki görseli yeniden çizilmek üzere geri alınınca updated_at yenilendi, sonraki
    # Puddlebys videosu öne geçti ve Etsy bitmeden onun görselleri çizildi. Önce açılan video önce biter.
    from datetime import timedelta

    from sqlmodel import Session

    from app.models import Scene, Video, Workflow, now

    with Session(engine) as session:
        wf = Workflow(name="sira2")
        session.add(wf)
        session.commit()
        first = Video(workflow_id=wf.id, status="gorsel_uretiliyor")
        second = Video(workflow_id=wf.id, status="gorsel_uretiliyor")
        session.add_all([first, second])
        session.commit()
        first.updated_at = now() + timedelta(hours=1)  # ilk video sonradan güncellendi
        session.add(first)
        a = Scene(video_id=first.id, order=1, image_prompt="p", image_status="bekliyor")
        b = Scene(video_id=second.id, order=1, image_prompt="p", image_status="bekliyor")
        session.add_all([a, b])
        session.commit()
        assert imaging.next_job(session) == ("scene", a.id)
        for row in (a, b, first, second, wf):
            session.delete(row)
        session.commit()


def test_sleep_is_blocked_before_a_long_production_step(monkeypatch):
    # 27 Ekim 21:03: LTX klipleri tek adımda saatlerce sürdü, engel adımdan sonra açıldığı için laptop uyudu.
    import asyncio

    calls: list = []
    monkeypatch.setattr(worker, "recover_interrupted", lambda: None)
    monkeypatch.setattr(worker, "awake_needed", lambda: True)
    monkeypatch.setattr(power, "keep_awake", lambda active: calls.append(active))

    def long_step():
        calls.append("adim")
        raise asyncio.CancelledError

    monkeypatch.setattr(worker, "tick", long_step)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(worker.run_forever())
    assert calls == [True, "adim", False]


def test_image_check_review_is_fail_open(monkeypatch, tmp_path: Path):
    # Gemini ve OmniRoute yoksa ya da kota bittiyse denetim atlanır.
    monkeypatch.setattr(image_check.media, "shrink_image", lambda src, dst, side: dst.write_bytes(b"jpg"))

    def down(*args, **kwargs):
        raise gemini.GeminiError("kota bitti")

    monkeypatch.setattr(gemini, "generate_json", down)
    assert REAL_REVIEW("k", ["m"], PNG, [], "p") == (None, "Otomatik kontrol yapılamadı")
    # Sayımı kod yapar: Gemini her figürü ayrı listeler, aynı karaktere iki eşleşme = kopya.
    twice = {"figures": [{"position": "left", "what": "puppy", "match": "Muffin"},
                         {"position": "right", "what": "puppy", "match": "muffin"},
                         {"position": "center", "what": "beardless man", "match": "none"}], "defects": ["Elde 6 parmak var."]}
    sent = []
    monkeypatch.setattr(gemini, "generate_json", lambda *a, **k: sent.append(a) or (twice, "m"))
    ok, note = REAL_REVIEW("k", [gemini.Route("u", "", "lite"), "direct"], PNG, [("Muffin", tmp_path / "m.png")], "p")
    assert not ok and "Muffin 2 kez çizilmiş." in note and "benzemeyen biri" in note and "6 parmak" in note
    assert "Reference image 1: Muffin" in sent[0][3] and len(sent[0][6]) == 2  # kare + referans
    assert sent[0][1][0] == "direct"  # OmniRoute görseli bozuyordu: doğrudan Gemini önce
    alone = {"figures": [{"position": "center", "what": "puppy", "match": "muffin"}], "defects": []}
    monkeypatch.setattr(gemini, "generate_json", lambda *a, **k: (alone, "m"))
    assert REAL_REVIEW("k", ["m"], PNG, [("Muffin", tmp_path / "m.png")], "p") == (True, "")
    monkeypatch.setattr(gemini, "generate_json", lambda *a, **k: ({"figures": [], "defects": []}, "m"))
    assert REAL_REVIEW("k", ["m"], PNG, [("Sam", tmp_path / "s.png")], "p") == (False, "Sam görselde yok.")


def test_image_check_rejects_dark_frames_even_without_gemini(monkeypatch, tmp_path: Path):
    # Video 9 (29 Ekim): akşam mutfak sahneleri neredeyse siyah çizildi (ortalama parlaklık 26-47), video giderek karardı.
    monkeypatch.setattr(image_check.media, "shrink_image", lambda src, dst, side: dst.write_bytes(b"jpg"))
    monkeypatch.setattr(image_check.media, "brightness", lambda path: 12.0)

    def down(*args, **kwargs):
        raise gemini.GeminiError("kota bitti")

    monkeypatch.setattr(gemini, "generate_json", down)
    ok, note = REAL_REVIEW("k", ["m"], PNG, [], "p")
    assert ok is False and "karanlık" in note
    monkeypatch.setattr(gemini, "generate_json", lambda *a, **k: ({"figures": [], "defects": []}, "m"))
    ok, note = REAL_REVIEW("k", ["m"], PNG, [], "p")
    assert ok is False and "karanlık" in note
    monkeypatch.setattr(image_check.media, "brightness", lambda path: 34.0)  # koyu ama okunur gece sahnesi
    assert REAL_REVIEW("k", ["m"], PNG, [], "p") == (True, "")
    monkeypatch.setattr(image_check.media, "brightness", lambda path: None)  # ölçülemezse engel olmaz
    assert REAL_REVIEW("k", ["m"], PNG, [], "p") == (True, "")


def test_image_prompt_asks_for_bright_lighting_at_any_time_of_day():
    prompt = imaging.flux_prompt("3d", "the girl laughs", "kitchen, evening", ["girl"])
    assert imaging.BRIGHT_LIGHTING in prompt
    assert "night" in imaging.PROMPT_SYSTEM.split("scenes[].setting")[1].split("\n")[0]


def test_brightness_reads_mean_luma_of_an_image(tmp_path: Path):
    if not media.tool():
        pytest.skip("ffmpeg yok")
    dark, light = tmp_path / "d.png", tmp_path / "l.png"
    media.run(["-f", "lavfi", "-i", "color=c=0x101010:s=64x36", "-frames:v", "1", str(dark)])
    media.run(["-f", "lavfi", "-i", "color=c=0xE0E0E0:s=64x36", "-frames:v", "1", str(light)])
    assert media.brightness(dark) < 40 < 180 < media.brightness(light)
    assert media.brightness(tmp_path / "yok.png") is None


def test_scenario_accepts_the_narrator_when_the_workflow_has_one():
    # Etsy love story demosu (29 Ekim): anlatıcılı hazır senaryo "workflow'daki karakterler arasında yok" hatası verdi.
    from app import options, scenario

    shots = [{"speaker": "Narrator", "line": "They met in the rain.", "description": "Mia and Leo at a bus stop.", "image": "new"},
             {"speaker": "Anlatıcı", "line": "Five years later.", "description": "A yellow umbrella.", "image": "new"},
             {"speaker": "Mia", "line": "Hi!", "description": "Mia smiles.", "image": "new"}]
    with_narrator = {"Mia": 1, options.NARRATOR_LABEL: None, options.NO_SPEAKER_LABEL: None}
    scenes = scenario.parse(json.dumps({"shots": shots}), with_narrator)["scenes"]
    assert [s["speaker"] for s in scenes] == [options.NARRATOR_LABEL, options.NARRATOR_LABEL, "Mia"]
    with pytest.raises(scenario.ScenarioError):  # anlatıcısız kanalda anlatıcı yine hata
        scenario.parse(json.dumps({"shots": shots}), {"Mia": 1, options.NO_SPEAKER_LABEL: None})


def test_guest_characters_count_like_the_family_in_the_scenario():
    # 29 Ekim: komşu Rose eklendi; karakter adları scenario.py'de ailenin adlarıyla sabitti.
    from app import scenario

    shots = [{"speaker": "Max", "line": "Hi!", "description": "Max at the door.", "image": "new"},
             {"speaker": "Rose", "line": "Hello, dear!", "description": "", "image": "same"},
             {"speaker": "Max", "line": "Wow!", "description": "Max, Ellie and Rose at the door.", "image": "new"}]
    scenes = scenario.parse(json.dumps({"shots": shots}), {"Max": 1, "Ellie": 2, "Rose": 3})["scenes"]
    assert scenes[1]["image"] == "yeni"  # Rose önceki görselde yok: başka yüzde konuşmasın
    assert any("3 named characters" in p for p in scenario.check(json.dumps({"shots": shots}), 0)["problems"])


def test_scenario_camera_angle_goes_to_the_front_of_the_image_prompt():
    # DG tarzı: omuz üstünden / gözünden / yandan açılar. Açı açıklamanın içinde kalınca model karakteri
    # yine önden çiziyordu; artık ayrı alan, istemin başında açık bir kamera cümlesi.
    from app import scenario

    def shot(speaker, desc, image, angle=""):
        return {"speaker": speaker, "line": "Hi!", "description": desc, "image": image, "shot": "close", "angle": angle}

    shots = [shot("Sam", "Over Max's shoulder: Sam kneels.", "new", "over_shoulder"),
             shot("Max", "Max answers.", "same"),
             shot("Max", "Sam's hands on Max's shoulders.", "new", "pov"),
             shot("Sam", "Sam smiles.", "new", "sideways")]
    scenes = scenario.parse(json.dumps({"shots": shots}), {"Sam": 1, "Max": 2})["scenes"]
    assert scenes[0]["camera"] == "yakın plan · omuz üstünden" and scenes[3]["camera"] == "yakın plan"
    # Omuz üstü görselde arkası dönük Max konuşamaz: "same" yeni görsele döner.
    assert scenes[1]["image"] == "yeni"
    problems = "\n".join(scenario.check(json.dumps({"shots": shots}), 0)["problems"])
    assert 'unknown angle "sideways"' in problems

    assert imaging.angle_of("yakın plan · omuz üstünden") == "over_shoulder" and imaging.angle_of("orta plan") == ""
    ots = imaging.camera_sentence("over_shoulder", [1, 2], speaker_id=1)
    assert ots.startswith("Over-the-shoulder shot") and "reference image 2" in ots and "reference image 1" in ots
    text, _ = imaging.scene_prompt("3d", "he kneels", "park", [(1, "a man"), (2, "a boy")], "flux", camera=ots)
    assert text.index("Over-the-shoulder") < text.index("Setting:")
    # Gözünden çekimde bakan kişi çizilmez, yalnız elleri görünür.
    assert imaging.pov_cast(["Sam", "Max"], "pov", "Max") == ["Max"]
    assert imaging.pov_cast(["Sam", "Max"], "side", "Max") == ["Sam", "Max"]
    assert "hands" in imaging.camera_sentence("pov", [2], speaker_id=2)


def test_fast_animation_plan_workflow_and_real_ffmpeg_crop_stretch(tmp_path: Path):
    # 5.65 sn'lik çekim tek parçada (121 kare) üretilir, sonra yavaşlatılır; çok uzunu yine parçalanır.
    assert video_gen.frames_for(5.65, "wan_hizli") == [121]
    assert video_gen.frames_for(3.0, "wan_hizli") == [73]
    assert len(video_gen.frames_for(9.0, "wan_hizli")) == 2
    wf = video_gen.build_wan_workflow("p", "x.png", 1280, 704, 121, 1, fast=True)
    assert wf["lora"]["inputs"]["lora_name"] == comfy.WAN_FAST_LORA and wf["shift"]["inputs"]["model"] == ["lora", 0]
    assert wf["sample"]["inputs"]["steps"] == video_gen.WAN_FAST_STEPS and wf["sample"]["inputs"]["cfg"] == 1.0
    assert "lora" not in video_gen.build_wan_workflow("p", "x.png", 1280, 704, 121, 1)
    assert "talks the whole time" in video_gen.prompt_system("wan_hizli")
    assert "gently closed mouth" in video_gen.prompt_system("wan")

    image = tmp_path / "g.png"
    media.run(["-f", "lavfi", "-i", "testsrc=size=1280x720", "-frames:v", "1", str(image)])
    start = tmp_path / "k.png"
    media.crop_framing(image, start, media.framing_for("yakin", 0.3), 640, 352)
    assert start.stat().st_size > 0
    seg = tmp_path / "s.mp4"
    media.run(["-f", "lavfi", "-i", "testsrc=size=640x352:rate=24", "-frames:v", "49", "-pix_fmt", "yuv420p", str(seg)])
    out = tmp_path / "o.mp4"
    media.fit_clip([seg], out, 2.6, 640, 352, stretch=1.3)
    decoded = subprocess.run([media.tool(), "-i", str(out), "-f", "null", "-"], capture_output=True, text=True).stderr
    frames = int(decoded.rsplit("frame=", 1)[1].split()[0])
    assert abs(frames - round(2.6 * media.FPS)) <= 1


def test_shot_mode_animates_every_talking_or_moving_shot():
    # DG'de karakterler her çekimde hareket eder; yarı sınırı konuşan çekimleri durağan fotoğrafa çeviriyordu.
    speakers = {"Emma": 1, "Yok": None}
    shots = [
        {"speaker": "Yok", "line": "", "motion": "runs"},
        {"speaker": "Emma", "line": "Hi.", "motion": ""},
        {"speaker": "Emma", "line": "Hello.", "motion": "waves"},
        {"speaker": "Yok", "line": "", "motion": ""},
        {"speaker": "Emma", "line": "Bye.", "motion": "", "teaser_of": 9},
    ]
    assert story.animated_shots(shots, speakers) == {0, 1, 2}


def test_autopilot_takes_scenario_video_to_queue_without_asking(tmp_path: Path, monkeypatch, fake_gemini):
    from app import autopilot

    monkeypatch.setattr(autopilot, "RETRY_WAIT_SECONDS", 0)
    sam, max_ = make_character("Sam"), make_character("Max")
    wf = complete_workflow(
        sam["id"], str(tmp_path), duration_sec=10, scene_mode="cekim", content_type="ingilizce",
        narrator_mode="yok", character_ids=[sam["id"], max_["id"]],
    )
    client.post("/api/music", files={"file": ("joy.mp3", b"ID3" + b"7" * 16, "audio/mpeg")},
                data={"title": "Neşeli", "mood": "neseli", "tempo": "orta", "genre": "ukulele"})
    shots = [
        {"n": n, "setting": "kitchen, morning", "speaker": "Sam" if n == 1 else "Max", "line": f"Line {n}!",
         "description": "They talk.", "motion": "waves", "emotion": "happy", "image": "new", "shot": "medium"}
        for n in (1, 2)
    ]
    script = json.dumps({"title": "Auto", "summary": "Deneme.", "shots": shots})
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "", "story_mode": "senaryo",
                                           "manual_story": script}).json()["id"]
    manual = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "Elle", "story_mode": "manuel",
                                              "manual_story": "Sam ve Max konuşur."}).json()["id"]

    client.put("/api/settings", json={"values": {"auto_approve": "false"}})
    write_stories()
    assert not autopilot.tick()
    assert client.get(f"/api/videos/{vid}").json()["status"] == "hikaye_onayi"

    client.put("/api/settings", json={"values": {"auto_approve": "true"}})
    for _ in range(10):
        autopilot.tick()
        make_images()
        write_stories()  # müzik tarifi
        if client.get(f"/api/videos/{vid}").json()["status"] == "kuyrukta":
            break
    v = client.get(f"/api/videos/{vid}").json()
    assert v["status"] == "kuyrukta" and v["music_approved"] and v["music_track"]
    assert client.get(f"/api/videos/{manual}").json()["status"] == "hikaye_onayi"  # yalnız hazır senaryo


def test_scenario_sfx_is_checked_kept_and_mixed_under_the_voice(tmp_path: Path, monkeypatch, fake_gemini):
    import array

    from app import autopilot, sfx

    def tone(path: Path, seconds: float, level: int) -> Path:
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(media.VOICE_RATE)
            w.writeframes(array.array("h", [level] * int(seconds * media.VOICE_RATE)).tobytes())
        return path

    # Ses izi: efekt kısılıp konuşmanın üstüne eklenir, taşma kırpılır.
    track = tmp_path / "iz.wav"
    media.build_voice_track([(tone(tmp_path / "v.wav", 0.5, 1000), 0.5)], 1.5, track, tmp_path,
                            [(tone(tmp_path / "e.wav", 1.0, 30000), 0.0)], 0.5)
    with wave.open(str(track), "rb") as w:
        samples = array.array("h", w.readframes(w.getnframes()))
    rate = media.VOICE_RATE
    assert samples[int(0.2 * rate)] == 15000 and samples[int(0.7 * rate)] == 16000 and samples[int(1.2 * rate)] == 0

    monkeypatch.setattr(autopilot, "RETRY_WAIT_SECONDS", 0)
    client.put("/api/settings", json={"values": {"video_model": "wan_hizli"}})  # önceki test LTX-2.3 seçmiş olabilir
    lib = tmp_path / "sfx"
    lib.mkdir()
    tone(lib / "gasp.wav", 0.4, 8000)
    (lib / "sfx.json").write_text(json.dumps({"gasp": {"file": "gasp.wav", "id": 1}}), encoding="utf-8")
    monkeypatch.setattr(sfx, "SFX_DIR", lib)
    monkeypatch.setattr(sfx, "MANIFEST", lib / "sfx.json")
    sam, max_ = make_character("Sam"), make_character("Max")
    wf = complete_workflow(
        sam["id"], str(tmp_path), duration_sec=10, scene_mode="cekim", content_type="ingilizce",
        narrator_mode="yok", character_ids=[sam["id"], max_["id"]],
    )
    client.post("/api/music", files={"file": ("joy.mp3", b"ID3" + b"8" * 16, "audio/mpeg")},
                data={"title": "Neşeli", "mood": "neseli", "tempo": "orta", "genre": "ukulele"})
    shots = [
        {"n": n, "setting": "kitchen, morning", "speaker": "Sam" if n == 1 else "Max", "line": f"Wow {n}!",
         "description": "They talk.", "motion": "", "emotion": "shocked", "image": "new", "shot": "medium", "sfx": fx}
        for n, fx in ((1, "Gasp"), (2, "explosion"))
    ]
    script = json.dumps({"title": "Sfx", "summary": "Deneme.", "shots": shots})
    checked = client.post("/api/videos/check-scenario", json={"workflow_id": wf["id"], "manual_story": script}).json()
    assert any('unknown sfx "explosion"' in p for p in checked["problems"])
    vid = client.post("/api/videos", json={"workflow_id": wf["id"], "topic": "", "story_mode": "senaryo",
                                           "manual_story": script}).json()["id"]
    write_stories()
    assert [s["sfx"] for s in client.get(f"/api/videos/{vid}").json()["scenes"]] == ["gasp", ""]

    mixed = []
    real = media.build_voice_track
    monkeypatch.setattr(media, "build_voice_track",
                        lambda parts, total, out, work, effects=(), volume=0.5: (mixed.append((effects, volume)),
                                                                                  real(parts, total, out, work, effects, volume)))
    for _ in range(10):
        autopilot.tick()
        make_images()
        write_stories()
        if client.get(f"/api/videos/{vid}").json()["status"] == "kuyrukta":
            break
    v = produce(vid, 100)
    assert v["status"] == "tamamlandi", v["error"]
    calls = [([(p.name, round(start, 2)) for p, start in effects], volume) for effects, volume in mixed]
    assert ([("gasp.wav", sfx.SFX_OFFSET)], 0.5) in calls  # kuyrukta önceki testlerin videoları da olabilir


def _engaging_scenario(**over) -> dict:
    shots = [{"setting": "park, afternoon, balloons, flower beds", "speaker": "Max", "line": f"Wow! Look {n}!",
              "image": "new"} for n in range(1, 91)]
    shots[9]["repeat"] = True
    shots[49]["repeat"] = True
    shots[29]["pause"] = "What will Ellie do?"
    data = {
        "youtube": {"title": "Ellie and the Dark House | Slow English Story (A2)"},
        "quiz": [{"question": f"Q{k}?", "options": ["a", "b", "c"], "answer": k} for k in range(3)],
        "replay": [60, 72],
        "vote": {"question": "What next?", "a": "Rose visits", "b": "Muffin runs"},
        "series": {"next_hook": "Who is at the door?"},
        "beats": {"surprise": [31], "funny": [12, 40]},
        "episode": 2,
        "thumbnails": [{"characters": ["Ellie"], "description": "Ellie screams at the dark door", "text": "A monster?!"}],
        "shots": shots,
    }
    data.update(over)
    return data


def test_engagement_reads_viewer_parts_from_scenario():
    # 29 Ekim: Sıra sende, Dur ve düşün, mini test, normal hızda tekrar ve oylama senaryodan okunur.
    from app import scenario

    got = scenario.engagement(json.dumps(_engaging_scenario()))
    assert got["repeat"] == [10, 50] and got["pause"] == {30: "What will Ellie do?"}
    assert len(got["quiz"]) == 3 and got["quiz"][2]["answer"] == 2
    assert got["replay"] == (60, 72) and got["vote"]["b"] == "Muffin runs" and got["next_hook"] == "Who is at the door?"
    broken = scenario.engagement(json.dumps(_engaging_scenario(replay=[80, 200], quiz=[{"question": "x", "options": ["a"]}])))
    assert broken["replay"] is None and broken["quiz"] == []
    assert scenario.engagement("{bozuk")["repeat"] == []


def test_learning_checker_wants_viewer_parts_and_no_cliches():
    from app import scenario

    good = json.dumps(_engaging_scenario())
    base = scenario.check(good, 0)["problems"]  # açı/yakın plan kuralları bu testin konusu değil
    assert scenario.check(good, 0, learning=True)["problems"] == base
    loose = json.dumps(_engaging_scenario(quiz=[], vote=None))
    assert scenario.check(loose, 0)["problems"] == base  # Etsy vb. öğrenme kanalı değil
    data = _engaging_scenario(quiz=[], replay=None, vote=None, series={}, beats={}, episode=None,
                              thumbnails=[{"characters": ["Max"], "description": "x", "text": "one two three four five"}],
                              youtube={"title": "Ellie Is Scared… Then Dad Does THIS! | Easy English"})
    data["shots"][89]["line"] = "Sharing is caring!"
    for s in data["shots"]:
        s.pop("repeat", None)
        s.pop("pause", None)
    joined = "\n".join(scenario.check(json.dumps(data), 0, learning=True)["problems"])
    for part in ('0 shots have "repeat"', '0 shots have a "pause"', '"quiz" needs exactly 3', '"replay" is missing',
                 '"vote" is missing', '"series.next_hook" is missing', '"beats.surprise"', '"beats.funny"',
                 'Shot 90: cliché "sharing is caring"', 'copies the "... Then Dad Does THIS!"',
                 'Thumbnail 1: text "one two three four five" is too long', '"episode" is missing'):
        assert part in joined, part


def test_cards_are_placed_inside_the_story_and_replay_runs_fast(tmp_path: Path, monkeypatch):
    # Sıra sende ve Dur ve düşün kartları çekimin bittiği anda araya girer; altyazı o kartlar kadar kayar.
    from types import SimpleNamespace

    rendered, layouts = [], []
    monkeypatch.setattr(cards, "installed", lambda: True)
    monkeypatch.setattr(cards, "render", lambda card, props, out: (rendered.append((card, props)), out.parent.mkdir(
        parents=True, exist_ok=True), out.write_bytes(b"x")))
    monkeypatch.setattr(cards, "still_uri", lambda video, at, work: f"kare@{at:.2f}")

    def fake_wrap(final, out, layout, music, volume, work):
        layouts.append(layout)
        out.write_bytes(b"kartli")

    monkeypatch.setattr(cards, "wrap", fake_wrap)
    monkeypatch.setattr(media, "probe_duration", lambda p: 100.0 if p.name.startswith("final") and p.read_bytes() == b"kartli"
                        else 60.0 if p.name.startswith("final") else 4.0)
    data = _engaging_scenario()
    v = SimpleNamespace(manual_story=json.dumps(data), story_mode="senaryo", title="T", topic="T")
    wf = SimpleNamespace(content_type="ingilizce", english_level="A2", name="Puddlebys (A2)")
    scenes = [SimpleNamespace(line=f"line {k}", audio_duration=1.5) for k in range(93)]  # 3 kanca + 90 çekim
    slots = [media.Slot(start=k * 2.0, length=2.0, clip=2.0) for k in range(93)]
    final = tmp_path / "final.mp4"
    final.write_bytes(b"ham")
    settings = {"intro_cards": "true", "opening": "true", "brand_color": "#7B1FE8", "music_volume": "0.25"}
    inserts, extra = worker.Job.add_cards(None, v, wf, final, tmp_path, 1920, 1080, settings, None, scenes, slots, 3)
    layout = layouts[0]
    names = [p.name if isinstance(p, Path) else p for p in layout]
    # kanca 0-6 sn, açılış, 10. çekimin sonuna kadar (3+10 = 13. sahne biter: 26 sn), Sıra sende, ...
    assert names[:4] == [(0.0, 6.0), "acilis.mp4", (6.0, 26.0), "tekrar_10.mp4"]
    assert names[4:6] == [(26.0, 66.0), "dusun_30.mp4"] and names[6] == (66.0, 106.0) and names[7] == "tekrar_50.mp4"
    assert names[8] == (106.0, None) and names[9] == "hizli_tekrar.mp4" and names[10] == (124.0, 150.0, cards.REPLAY_SPEED)
    assert names[11:] == ["test.mp4", "kapanis.mp4"]
    repeat = next(p for c, p in rendered if c == "SiraSende")
    assert repeat["line"] == "line 12" and repeat["seconds"] == cards.repeat_seconds(1.5) and repeat["image"] == "kare@25.90"
    outro = next(p for c, p in rendered if c == "Kapanis")
    assert outro["vote"]["a"] == "Rose visits" and outro["next_hook"] == "Who is at the door?"
    assert inserts == [(6.0, 4.0), (26.0, 4.0), (66.0, 4.0), (106.0, 4.0)]
    assert extra == pytest.approx(4.0 * 7 + 26.0 / cards.REPLAY_SPEED)  # 7 kart (kelime listesi yok) + hızlı tekrar
    assert (tmp_path / "final_kartsiz.mp4").read_bytes() == b"ham"


def test_wrap_speeds_up_replay_piece(tmp_path: Path):
    # Normal hızda tekrar: parça 1.4 kat hızlı oynar (görüntü ve ses birlikte).
    src = tmp_path / "final.mp4"
    media.run(["-f", "lavfi", "-i", "testsrc=size=320x180:rate=24:duration=4", "-f", "lavfi", "-i",
               "sine=frequency=440:duration=4", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(src)], cwd=tmp_path)
    out = tmp_path / "out.mp4"
    cards.wrap(src, out, [(0.0, 1.0), (1.0, 3.8, 1.4)], None, 0.25, tmp_path)
    assert abs(media.probe_duration(out) - (1.0 + 2.8 / 1.4)) < 0.15


def test_thumbnails_are_drawn_for_each_idea_with_speaker_first(tmp_path: Path, monkeypatch):
    # 29 Ekim: kapak sahne görselinden değil, kapağa özel FLUX çiziminden; balonu söyleyen karakter referans 1.
    from types import SimpleNamespace

    from app import scenario, thumbs

    story_text = json.dumps({"episode": 3, "thumbnails": [
        {"characters": ["Max", "Ellie"], "description": "Ellie screams", "text": "A monster?!", "speaker": "Ellie"},
        {"characters": ["Nobody"], "description": "x", "text": "y"},
        {"characters": ["Sam"], "description": "Sam falls off the chair", "text": "I'm a pro!"},
    ], "shots": []})
    assert [t["speaker"] for t in scenario.thumbnails(story_text)] == ["Ellie", "Nobody", "Sam"]
    monkeypatch.setattr(imaging, "current_image_model", lambda: "flux")
    monkeypatch.setattr(cards, "installed", lambda: True)
    monkeypatch.setattr(thumbs.story, "speaker_options", lambda session, wf: {"Max": 3, "Ellie": 4, "Sam": 1, "Yok": None})
    monkeypatch.setattr(imaging, "character_tag_for", lambda cid: f"tag{cid}")
    jobs, stills = [], []
    monkeypatch.setattr(imaging, "thumbnail_job", lambda session, ids, prompt, seed: (jobs.append((ids, prompt)), "job")[1])
    monkeypatch.setattr(imaging, "render", lambda job: PNG)
    monkeypatch.setattr(media, "run", lambda args, cwd=None: Path(args[-1]).write_bytes(b"jpg"))
    monkeypatch.setattr(cards, "still", lambda card, props, out: (stills.append(props), out.write_bytes(b"kapak")))
    v = SimpleNamespace(story_mode="senaryo", manual_story=story_text)
    wf = SimpleNamespace(name="Puddle Street English (A2)", english_level="A2", style="3d", custom_style="")
    covers = thumbs.make(v, wf, tmp_path, "#7B1FE8")
    assert [c.name for c in covers] == ["kapak_1.jpg", "kapak_2.jpg"]  # "Nobody" kanalda yok, atlandı
    assert jobs[0][0] == [4, 3] and "tag4 (reference image 1)" in jobs[0][1] and "Moment: Ellie screams" in jobs[0][1]
    assert stills[0]["text"] == "A monster?!" and stills[0]["episode"] == 3 and stills[0]["channel"] == "Puddle Street English"
    assert stills[1]["text"] == "I'm a pro!"


def test_voice_expressiveness_reads_english_emotions():
    # 2 Kasım: İngilizce kanalın duyguları (excited, sleepy...) Türkçe listeye uymuyordu; her replik düz 0.5'teydi.
    from app.worker import expressiveness

    assert expressiveness("overjoyed", 0.5) == (0.75, 0.4)
    assert expressiveness("Panicked", 0.5) == (0.75, 0.4)
    assert expressiveness("sleepy", 0.5) == (0.35, 0.5)
    assert expressiveness("playful", 0.5) == (0.6, 0.45)
    assert expressiveness("heyecanlı", 0.5) == (0.75, 0.4)
    assert expressiveness("", 0.5) == (0.5, 0.5)


def test_private_rooms_get_no_background_strangers():
    # 2 Kasım: yatak odası, banyo ve evin önünde bile yabancılar çiziliyordu.
    from app.imaging import EMPTY_BACKGROUND, LIVELY_BACKGROUND, background_line, flux_prompt

    assert background_line("Ellie's bedroom, early morning, purple walls") == EMPTY_BACKGROUND
    assert background_line("old two-story house at the end of the street, Halloween evening") == EMPTY_BACKGROUND
    assert background_line("friendly neighborhood street, Halloween evening, jack-o'-lanterns") == LIVELY_BACKGROUND
    assert background_line("elementary school gate, morning, green iron gate") == LIVELY_BACKGROUND
    assert background_line("evening market square, lanterns") == LIVELY_BACKGROUND
    assert "no other people" in flux_prompt("3D", "Ellie yawns", "Puddleby family bathroom, morning", ["Ellie"])


def test_resume_redraws_missing_images_before_production(tmp_path: Path, fake_gemini):
    # 2 Kasım: ev içi kalabalık görselleri silinen video "Devam et" ile önce görsellerini çizer.
    from sqlmodel import Session, select

    from app.models import Scene

    character = make_character("Ece")
    wf = complete_workflow(character["id"], str(tmp_path))
    vid = ready_video(wf["id"], "Sabah")
    client.post(f"/api/videos/{vid}/start")
    client.post(f"/api/videos/{vid}/pause")
    with Session(engine) as session:
        scene = session.exec(select(Scene).where(Scene.video_id == vid)).first()
        scene.image_status = "yok"
        session.add(scene)
        session.commit()
        sid = scene.id
    v = client.post(f"/api/videos/{vid}/resume").json()
    assert v["status"] == "gorsel_uretiliyor"
    assert next(s for s in v["scenes"] if s["id"] == sid)["image_status"] == "bekliyor"


def test_finished_learning_video_starts_short_cutting(monkeypatch):
    # 2 Kasım: video bitince 3 Short kendiliğinden kesilir; senaryosunda 3 short yoksa başlamaz.
    from types import SimpleNamespace

    from app import worker

    started = []
    monkeypatch.setattr(worker.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    wf = SimpleNamespace(content_type="ingilizce")
    story = json.dumps({"shots": [], "shorts": [{"shots": [1, 9]}, {"shots": [20, 30]}, {"shots": [40, 50]}]})
    assert worker.start_shorts(SimpleNamespace(id=7, story_mode="senaryo", manual_story=story), wf)
    chain = started[0][-1]
    assert "'--video', '7'" in chain and "yukleme_paketi.py', '7'" in chain
    compile(chain, "zincir", "exec")  # zincir geçerli Python
    two = json.dumps({"shots": [], "shorts": [{"shots": [1, 9]}, {"shots": [20, 30]}]})
    assert not worker.start_shorts(SimpleNamespace(id=8, story_mode="senaryo", manual_story=two), wf)
    assert not worker.start_shorts(SimpleNamespace(id=9, story_mode="ai", manual_story=story), wf)
    assert len(started) == 1


def test_short_script_finds_publish_date_from_calendar(tmp_path: Path):
    spec = importlib.util.spec_from_file_location("short_kes", Path(__file__).parents[2] / "scripts" / "short_kes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cal = tmp_path / "t.json"
    cal.write_text(json.dumps({"videolar": [
        {"tarih": "2026-11-03", "tur": "uzun", "baslik": "Ellie Won't Get Up! ⏰ Crazy Morning Slow English Story (A2)"},
        {"tarih": "2026-11-07", "tur": "uzun", "baslik": "What Can Max Buy With $10? 🛒 Supermarket Story"}]}), encoding="utf-8")
    story = json.dumps({"youtube": {"title": "What Can Max Buy With $10? 🛒 Supermarket Story"}})
    assert mod.publish_date(story, [cal]) == "2026-11-07"
    near = json.dumps({"youtube": {"title": "Ellie Won't Get Up! Crazy Morning (A2) | Muffin English"}})
    assert mod.publish_date(near, [cal]) == "2026-11-03"
    assert mod.publish_date(json.dumps({"title": "Totally different"}), [cal]) == ""


def test_music_stops_at_new_place_and_story_beats():
    # 2 Kasım: DG'deki gibi müzik mini hikaye başında ve sürpriz/komik anda kısa susar.
    stops = media.music_stops(["ev", "ev", "market", "market", "market"], [0, 2, 4, 6, 8], [4])
    assert stops == [(3.4, 4.9), (7.9, 9.6)]
    # Yakın aralıklar birleşir; ilk sahne mekân değişimi sayılmaz.
    assert media.music_stops(["a", "b", "b"], [0, 2, 3], [2]) == [(1.4, 4.6)]
    job = media.Final(clips=[], starts=[0], total=10, voice=Path("v.wav"), music=Path("m.wav"), music_volume=0.3,
                      ass=None, out=Path("o.mp4"), music_stops=stops)
    graph = ";".join(media._audio_graph(job, 0))
    assert "volume='clip(max((3.400-t)/0.3,(t-4.900)/0.3),0,1)*" in graph and ":eval=frame" in graph
    plain = media.Final(clips=[], starts=[0], total=10, voice=Path("v.wav"), music=Path("m.wav"), music_volume=0.3,
                        ass=None, out=Path("o.mp4"))
    assert "eval=frame" not in ";".join(media._audio_graph(plain, 0))
