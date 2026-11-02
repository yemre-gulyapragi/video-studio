"""Laptop işçisi: onaylı storyboard ve müzikten final videoyu üretir.

Aşamalar (6 GB'ta aynı anda tek model, aşama aşama):
  1. ses         tüm replikler Chatterbox ile karakter sesinden
  2. altyazi     faster-whisper kelime zamanları (metin senaryodan)
  3. klip        "video" sahneleri LTX-Video ile (ComfyUI), "kamera" sahneleri FFmpeg kamera hareketiyle
  4. dudak       karakterin konuştuğu sahneler: gerçekçide MuseTalk, anime/3D'de sese göre ağız aç-kapa
  5. birlestirme geçişler, ses izi, müzik (konuşmada kısılır), altyazı, çıktı klasörü
Her replik, klip parçası ve dudak klibi bittiği anda diske yazılır. Duraklatılan veya iptal
edilen iş kalan parçadan devam eder. Uygulama kapanırken üretimde olan iş "yarım kaldı" olur;
açılışta kullanıcıya sorulur. Her adımdan önce güç yönetimine (power) sorulur.
"""

import asyncio
import json
import logging
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from sqlmodel import Session, select

from app import (cards, comfy, comfy_process, gpu, imaging, lips, ltx_gen, media, options, power, scenario, sfx, story,
                 subtitles, thumbs, video_gen, voice)
from app.db import DATA_DIR, ROOT_DIR, UPLOAD_DIR, engine
from app.models import Character, CharacterImage, Scene, Video, Worker, Workflow, now
from app.routers.settings import read_all

log = logging.getLogger("videostudio.worker")
TICK_SECONDS = 1.5
STAGE_WEIGHTS = {"ses": 0.15, "altyazi": 0.05, "klip": 0.55, "dudak": 0.15, "birlestirme": 0.1}
# LTX-Video lisansı içeriğin yapay zeka ile üretildiğinin belirtilmesini istiyor.
AI_NOTICE = {"tr": "Bu video yapay zeka ile üretilmiştir.", "en": "This video was made with AI."}
# Senaryo duyguları Türkçe ya da İngilizce yazılır; ikisi de kök olarak aranır (excit -> excited, exciting).
STRONG = ("heyecan", "korku", "öfke", "kızgın", "şaşkın", "coşku", "panik", "sevinç", "neşe", "çığlık",
          "excit", "overjoy", "shock", "panic", "scare", "afraid", "terrif", "angry", "furious", "amaz",
          "surpris", "urgent", "thrill", "yell", "scream", "laugh", "giggl", "disgust", "frustrat")
LIVELY = ("mutlu", "meraklı", "gurur", "şakacı", "happy", "playful", "proud", "amused", "curious", "cheer",
          "confiden", "brave", "hopeful", "eager", "silly", "mischiev", "worried", "nervous", "confused",
          "embarrass", "stress", "upset", "sulk")
CALM = ("sakin", "hüzün", "üzgün", "huzur", "yorgun", "düşünceli", "fısıl", "uykulu",
        "calm", "sad", "tired", "sleepy", "whisper", "thoughtful", "gentle", "warm", "touched", "relieved",
        "shy", "crying", "mysterious")
SLOW_CFG = 0.3


def accent_scenes(v: Video, scenes: list[Scene]) -> list[int]:
    """Senaryonun beats alanındaki sürpriz ve komik çekimler (sahne sırası, 0'dan); müzik orada susar."""
    if v.story_mode != "senaryo":
        return []
    try:
        beats = scenario._merge_parts(v.manual_story).get("beats") or {}
    except scenario.ScenarioError:
        return []
    shots = [n for key in ("surprise", "funny") for n in (beats.get(key) or []) if isinstance(n, int)]
    order = {s.order: i for i, s in enumerate(scenes)}
    return sorted({order[n] for n in shots if n in order})


def start_shorts(v: Video, wf: Workflow) -> bool:
    """2 Kasım: öğrenme videosu bitince senaryodaki 3 Short arka planda kesilir (scripts/short_kes.py), sonra
    yükleme paketi hazırlanır (scripts/yukleme_paketi.py). Short'lar teslim klasörünün yanında
    "<gün> günün 3 short videosu"; günlük data/shorts.log."""
    if wf.content_type != "ingilizce" or v.story_mode != "senaryo":
        return False
    try:
        shorts = scenario._merge_parts(v.manual_story).get("shorts")
    except scenario.ScenarioError:
        return False
    if not isinstance(shorts, list) or len(shorts) < 3:
        return False
    # Short'lar ve yükleme paketi (YUKLEME_LISTESI.txt: bölüm zamanları, sabit yorum; CEVIRILER.txt: 10 dil)
    # sırayla çalışır; paket Short klasörünün adını listeye yazar.
    shorts_script = ROOT_DIR / "scripts" / "short_kes.py"
    pack_script = ROOT_DIR / "scripts" / "yukleme_paketi.py"
    if not shorts_script.exists():
        return False
    runs = [[str(shorts_script), "--video", str(v.id)]]
    if pack_script.exists():
        runs.append([str(pack_script), str(v.id)])
    chain = f"import subprocess, sys\nfor args in {runs!r}:\n    subprocess.run([sys.executable, *args])"
    with (DATA_DIR / "shorts.log").open("ab") as out:
        subprocess.Popen([sys.executable, "-c", chain], cwd=ROOT_DIR, stdout=out, stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return True


class Stopped(Exception):
    pass


def slug(text: str) -> str:
    text = text.replace("İ", "i").lower()
    for src, dst in zip("çğıöşüâî", "cgiosuai"):
        text = text.replace(src, dst)
    return re.sub(r"[^a-z0-9]+", "-", text)[:60].strip("-") or "video"


def ensure_laptop_worker(session: Session) -> Worker:
    worker = session.exec(select(Worker).where(Worker.kind == "laptop")).first()
    if not worker:
        worker = Worker(kind="laptop")
        session.add(worker)
        session.commit()
        session.refresh(worker)
    return worker


def recover_interrupted() -> None:
    """Uygulama kapanırken üretimde kalan laptop işi "yarım kaldı" olur; devamı kullanıcıya sorulur."""
    with Session(engine) as session:
        for v in session.exec(select(Video).where(Video.status == "uretiliyor", Video.worker == "laptop")):
            v.status = "yarim_kaldi"
            session.add(v)
        worker = ensure_laptop_worker(session)
        worker.status = "bosta"
        session.add(worker)
        session.commit()


def platform(wf: Workflow) -> dict:
    return options.PLATFORMS.get(wf.platform or "", options.PLATFORMS["reels"])


def resolution(wf: Workflow) -> tuple[int, int]:
    w, h = platform(wf)["resolution"].split("x")
    return int(w), int(h)


def scene_slots(wf: Workflow, scenes: list[Scene]) -> list[media.Slot]:
    durations = [s.audio_duration if s.line.strip() else None for s in scenes]
    if shot_mode(wf):  # örnek kanal ritmi: çekim replik kadar sürer, boşluk bırakılmaz
        return media.timeline(durations, silent=media.MIN_SCENE)
    scene_min = (wf.duration_sec or 0) / len(scenes) if scenes else 0.0
    return media.timeline(durations, scene_min)


def upload_path(rel: str | None) -> Path | None:
    path = UPLOAD_DIR / rel if rel else None
    return path if path and path.is_file() else None


def reference_images(session: Session, character_id: int | None) -> list[str]:
    if not character_id:
        return []
    rows = session.exec(select(CharacterImage).where(CharacterImage.character_id == character_id))
    return [str(path) for row in rows if (path := upload_path(row.path))]


def voice_for(session: Session, wf: Workflow, scene: Scene) -> Path | None:
    """Konuşan karakterin sesi; anlatıcı satırında anlatıcı sesi. Yoksa Chatterbox'ın hazır sesi."""
    if scene.speaker_character_id:
        c = session.get(Character, scene.speaker_character_id)
        return upload_path(c.voice_path) if c else None
    if wf.narrator_mode == "ayri":
        return upload_path(wf.narrator_voice_path)
    if wf.narrator_mode == "karakter" and wf.narrator_character_id:
        c = session.get(Character, wf.narrator_character_id)
        return upload_path(c.voice_path) if c else None
    return None


def expressiveness(emotion: str, base: float) -> tuple[float, float]:
    e = emotion.lower()
    if any(k in e for k in STRONG):
        return min(base + 0.25, 1.0), 0.4
    if any(k in e for k in CALM):
        return max(base - 0.15, 0.25), 0.5
    if any(k in e for k in LIVELY):
        return min(base + 0.1, 1.0), 0.45
    return base, 0.5


def _float(value: str, default: float) -> float:
    try:
        return float(value)
    except ValueError:
        return default


def spoken(scenes: list[Scene]) -> list[Scene]:
    return [s for s in scenes if s.line.strip()]


def shot_mode(wf: Workflow) -> bool:
    return wf.scene_mode == "cekim"


def needs_lips(wf: Workflow, s: Scene) -> bool:
    # Çekim çekim modunda (öğrenme kanalı tarzı) ağız hareketi yok; uzun videoda saatler sürerdi.
    # Hızlı animasyonda konuşmayı Wan, LTX-2.3'te sese göre LTX çiziyor; MuseTalk çizgi yüzü bozuyor.
    if s.kind == "video" and video_gen.current_model() in video_gen.TALKING_MODELS:
        return False
    return lips.needed(s) and not shot_mode(wf)


def focus_x(scene: Scene) -> float:
    """Konuşan karakterin karedeki yatay yeri (0-1). Karakterler soldan sağa sahne şeritlerinde dizili."""
    try:
        ids = [r.get("character_id") for r in json.loads(scene.image_regions)] if scene.image_regions else []
    except (ValueError, AttributeError):
        ids = []
    if len(ids) > 1 and scene.speaker_character_id in ids:
        return (ids.index(scene.speaker_character_id) + 0.5) / len(ids)
    return 0.5


def framing(wf: Workflow, scene: Scene) -> media.Framing:
    if not shot_mode(wf):
        return media.WIDE
    # Görseli başka sahneden alan çekim aynı kareyi tekrar göstermesin: kadraj verilmemişse orta plan.
    shot = scene.shot or ("orta" if scene.image_from else "genis")
    return media.framing_for(shot, focus_x(scene))


def has_audio(s: Scene) -> bool:
    return bool(s.audio_duration) and upload_path(s.audio_path) is not None


def update_progress(v: Video, scenes: list[Scene], stage: str) -> None:
    lines = spoken(scenes)
    talking = [s for s in scenes if s.lip_status]
    done = {
        "ses": sum(has_audio(s) for s in lines) / len(lines) if lines else 1.0,
        "altyazi": sum(bool(s.words_json) for s in lines) / len(lines) if lines else 1.0,
        "klip": sum(s.status == "tamamlandi" for s in scenes) / len(scenes) if scenes else 1.0,
        "dudak": sum(s.lip_status in ("tamam", "atlandi") for s in talking) / len(talking) if talking else 1.0,
        "birlestirme": 1.0 if v.status == "tamamlandi" else 0.0,
    }
    v.stage = stage
    v.progress = round(sum(STAGE_WEIGHTS[k] * done[k] for k in STAGE_WEIGHTS), 3)
    v.updated_at = now()


class Job:
    """Tek bir videonun üretim bağlamı; her adım veritabanından taze okur."""

    def __init__(self, video_id: int):
        self.id = video_id

    def load(self, session: Session) -> tuple[Video, Workflow, list[Scene]]:
        v = session.get(Video, self.id)
        wf = session.get(Workflow, v.workflow_id)
        scenes = list(session.exec(select(Scene).where(Scene.video_id == v.id).order_by(Scene.order)))
        return v, wf, scenes

    def stopped(self) -> bool:
        if power.interrupt():
            return True
        with Session(engine) as session:
            v = session.get(Video, self.id)
            return not v or v.status != "uretiliyor"

    def save_scene(self, scene_id: int, stage: str, **fields) -> None:
        with Session(engine) as session:
            s = session.get(Scene, scene_id)
            for k, val in fields.items():
                setattr(s, k, val)
            session.add(s)
            session.flush()
            v, _, scenes = self.load(session)
            update_progress(v, scenes, stage)
            session.add(v)
            session.commit()

    def work_dir(self, name: str) -> Path:
        path = UPLOAD_DIR / "videos" / str(self.id) / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def step(self) -> None:
        with Session(engine) as session:
            v, wf, scenes = self.load(session)
            lines = spoken(scenes)
            if any(not has_audio(s) for s in lines):
                return self.voices(session, v, wf, scenes)
            if any(not s.words_json for s in lines):
                return self.align(session, wf, lines)
            pending = [s for s in scenes if s.status != "tamamlandi"]
            if pending:
                self.mark(session, v, scenes, "klip")
                moving = [s for s in pending if s.kind == "video"]
                if moving and video_gen.current_model() == "ltx23":
                    if any(not s.video_prompt for s in moving):
                        session.close()
                        return video_gen.write_prompts(self.id)
                    return self.ltx_clips(session, wf, scenes, moving)
                return self.clip(session, wf, scenes, pending[0])
            talking = [s for s in scenes if s.lip_status == "bekliyor"]
            if talking:
                self.mark(session, v, scenes, "dudak")
                return self.lip_sync(session, wf, talking)
            return self.finish(session, v, wf, scenes)

    def mark(self, session: Session, v: Video, scenes: list[Scene], stage: str) -> None:
        if v.stage != stage:
            update_progress(v, scenes, stage)
            session.add(v)
            session.commit()

    def voices(self, session: Session, v: Video, wf: Workflow, scenes: list[Scene]) -> None:
        settings = read_all(session)
        base = _float(settings["voice_exaggeration"], 0.5)
        folder = self.work_dir("ses")
        items = []
        for s in spoken(scenes):
            if has_audio(s):
                continue
            exaggeration, cfg = expressiveness(s.emotion, base)
            if wf.content_type == "ingilizce":
                cfg = min(cfg, SLOW_CFG)  # Chatterbox'ta düşük cfg daha yavaş ve tane tane konuşturur
            ref = voice_for(session, wf, s)
            items.append({
                "id": s.id,
                "text": s.line.strip(),
                "voice": str(ref) if ref else None,
                "out": str(folder / f"replik_{s.order:02d}.wav"),
                "exaggeration": exaggeration,
                "cfg": cfg,
                "seed": s.image_seed or s.id,
            })
        language = wf.language or "tr"
        update_progress(v, scenes, "ses")
        session.add(v)
        session.commit()
        session.close()
        errors: list[str] = []

        def on_result(msg: dict) -> None:
            if not msg.get("ok"):
                errors.append(f"Sahne repliği seslendirilemedi: {msg.get('error', '?')}")
                return
            out = Path(next(i["out"] for i in items if i["id"] == msg["id"]))
            # Ses değişince ona bağlı zamanlama ve klip yeniden yapılır.
            self.save_scene(
                msg["id"], "ses",
                audio_path=out.relative_to(UPLOAD_DIR).as_posix(),
                audio_duration=float(msg["duration"]),
                words_json="",
                status="bekliyor",
            )

        try:
            voice.synthesize(items, language, on_result, self.stopped)
        except voice.VoiceStopped:
            raise Stopped()
        if errors:
            raise voice.VoiceError(errors[0])

    def align(self, session: Session, wf: Workflow, lines: list[Scene]) -> None:
        todo = {s.id: s for s in lines if not s.words_json}
        items = [{"id": s.id, "audio": str(UPLOAD_DIR / s.audio_path), "text": s.line.strip()} for s in todo.values()]
        texts = {s.id: (s.line.strip(), s.audio_duration) for s in todo.values()}
        session.close()

        def store(scene_id: int, recognized: list[dict]) -> None:
            text, duration = texts[scene_id]
            words = subtitles.align(text, recognized, duration)
            self.save_scene(scene_id, "altyazi", words_json=json.dumps(
                [{"w": w.text, "s": round(w.start, 3), "e": round(w.end, 3)} for w in words], ensure_ascii=False
            ))

        try:
            voice.transcribe(items, wf.language or "tr", lambda m: store(m["id"], m.get("words") or []), self.stopped)
        except voice.VoiceStopped:
            raise Stopped()
        except voice.VoiceError as exc:
            # Altyazı videoyu durdurmasın: zaman tahmini kelime uzunluklarından yapılır.
            log.warning("Altyazı zamanlaması yapılamadı, tahmini zaman kullanılacak: %s", exc)
        for scene_id in todo:
            with Session(engine) as s2:
                if not s2.get(Scene, scene_id).words_json:
                    store(scene_id, [])

    def clip(self, session: Session, wf: Workflow, scenes: list[Scene], scene: Scene) -> None:
        model = video_gen.current_model()
        if scene.kind == "video" and not comfy_process.model_status()[video_gen.STATUS_KEY[model]]:
            raise media.MediaError(
                f"Video modeli ({video_gen.MODELS[model]}) kurulu değil. Proje klasöründe scripts\\comfyui_kur.py "
                "çalıştırılmalı ya da API / Motor Ayarları'ndan diğer video modeli seçilmeli."
            )
        if scene.kind == "video" and not scene.video_prompt:
            session.close()
            return video_gen.write_prompts(self.id)
        slots = scene_slots(wf, scenes)
        slot = slots[scenes.index(scene)]
        image = upload_path(scene.image_path)
        if not image:
            raise media.MediaError(f"Sahne {scene.order} görseli bulunamadı")
        width, height = resolution(wf)
        folder = self.work_dir("klipler")
        out = folder / f"sahne_{scene.order:02d}.mp4"
        kind, prompt, seed = scene.kind, scene.video_prompt, scene.image_seed or scene.id
        motion = media.pick_motion(scene.camera, scene.order)
        frame = framing(wf, scene)
        scene_id, talking = scene.id, needs_lips(wf, scene)
        aspect = platform(wf)["aspect"]
        session.close()
        if kind == "video":
            if frame != media.WIDE:  # çekim çekim: klip yakın/orta kadrajdan başlar
                start = folder / f"sahne_{scene.order:02d}_kadraj.png"
                media.crop_framing(image, start, frame, width, height)
                image = start
            try:
                video_gen.make_clip(image, prompt, seed, slot.clip, aspect, out, (width, height), folder, self.stopped)
            except comfy.ComfyStopped:
                raise Stopped()
        else:
            media.render_still(image, out, slot.clip, motion, width, height, frame)
        self.save_scene(
            scene_id, "klip",
            clip_path=out.relative_to(UPLOAD_DIR).as_posix(), clip_duration=slot.clip, status="tamamlandi",
            lip_status="bekliyor" if talking else "", lip_note="",
        )
        power.clip_done(kind)

    def ltx_clips(self, session: Session, wf: Workflow, scenes: list[Scene], batch: list[Scene]) -> None:
        """Hareketli çekimlerin hepsi LTX-2.3 ile tek seferde (model bir kez yüklenir). Konuşan çekimde video
        replik sesine göre üretilir. Biten klip hemen kaydedilir; iş kesilirse kalanlardan devam edilir."""
        if not ltx_gen.installed():
            raise media.MediaError(
                "LTX-2.3 kurulu değil (engines\\Wan2GP). API / Motor Ayarları'ndan başka video modeli seç."
            )
        slots = scene_slots(wf, scenes)
        width, height = resolution(wf)
        gen_w, gen_h = ltx_gen.size_for(platform(wf)["aspect"])
        folder = self.work_dir("klipler")
        raw = folder / "ltx"
        items, targets = [], {}
        for s in batch:
            seconds = slots[scenes.index(s)].clip
            image = upload_path(s.image_path)
            if not image:
                raise media.MediaError(f"Sahne {s.order} görseli bulunamadı")
            frame = framing(wf, s)
            if frame != media.WIDE:  # çekim çekim: klip yakın/orta kadrajdan başlar
                start = folder / f"sahne_{s.order:02d}_kadraj.png"
                media.crop_framing(image, start, frame, gen_w, gen_h)
                image = start
            speaks = bool(s.line.strip()) and has_audio(s)
            audio = None
            if speaks:
                audio = ltx_gen.padded_voice(UPLOAD_DIR / s.audio_path, seconds, raw / f"sahne_{s.order:02d}_ses.wav")
            out = raw / f"sahne_{s.order:02d}_ltx.mp4"
            items.append({
                "id": s.id, "image": str(image), "audio": str(audio) if audio else None,
                "prompt": ltx_gen.prompt_with_line(s.video_prompt, s.line if speaks else ""),
                "seconds": seconds, "seed": s.image_seed or s.id, "width": gen_w, "height": gen_h, "out": str(out),
            })
            targets[s.id] = (out, folder / f"sahne_{s.order:02d}.mp4", seconds)
        session.close()
        errors: list[str] = []

        def on_result(msg: dict) -> None:
            if not msg.get("ok"):
                errors.append(f"LTX klibi üretilemedi: {msg.get('error', '?')}")
                return
            produced, final, seconds = targets[msg["id"]]
            media.fit_clip([produced], final, seconds, width, height)
            self.save_scene(msg["id"], "klip", clip_path=final.relative_to(UPLOAD_DIR).as_posix(),
                            clip_duration=seconds, status="tamamlandi", lip_status="", lip_note="")
            power.clip_done("video")

        try:
            ltx_gen.run(items, raw / "gecici", on_result, self.stopped)
        except voice.VoiceStopped:
            raise Stopped()
        if errors:
            raise media.MediaError(errors[0])

    def lip_sync(self, session: Session, wf: Workflow, talking: list[Scene]) -> None:
        folder = self.work_dir("klipler")
        mode, fallback = lips.mode_for(wf), lips.fallback_for(wf)
        items = [
            {
                "id": s.id,
                "mode": mode,
                "fallback": fallback,
                "video": str(folder / f"sahne_{s.order:02d}.mp4"),
                "audio": str(UPLOAD_DIR / s.audio_path),
                "audio_start": media.LEAD,
                "duration": s.audio_duration,
                "out": str(folder / f"sahne_{s.order:02d}_dudak.mp4"),
                # Karede birden fazla yüz varsa konuşanı bulmak için.
                "refs": reference_images(session, s.speaker_character_id),
            }
            for s in talking
        ]
        outs = {i["id"]: Path(i["out"]) for i in items}
        session.close()
        errors: list[str] = []

        def on_result(msg: dict) -> None:
            if not msg.get("ok"):
                errors.append(f"Dudak senkronu yapılamadı: {msg.get('error', '?')}")
            elif msg.get("skipped"):
                self.save_scene(msg["id"], "dudak", lip_status="atlandi", lip_note=msg.get("note", ""))
            else:
                rel = outs[msg["id"]].relative_to(UPLOAD_DIR).as_posix()
                self.save_scene(msg["id"], "dudak", clip_path=rel, lip_status="tamam", lip_note="")

        try:
            lips.run(items, on_result, self.stopped)
        except voice.VoiceStopped:
            raise Stopped()
        if errors:
            raise voice.VoiceError(errors[0])

    def finish(self, session: Session, v: Video, wf: Workflow, scenes: list[Scene]) -> None:
        settings = read_all(session)
        update_progress(v, scenes, "birlestirme")
        session.add(v)
        session.commit()
        for obj in (v, wf, *scenes):
            session.refresh(obj)
        session.expunge_all()
        session.close()
        width, height = resolution(wf)
        work = self.work_dir("final")
        slots = scene_slots(wf, scenes)
        total = round(slots[-1].start + slots[-1].length, 3)

        voice_parts, srt_cues, burn_cues, line_cues = [], [], [], []
        vertical = height > width
        for s, slot in zip(scenes, slots):
            if not s.line.strip():
                continue
            voice_parts.append((UPLOAD_DIR / s.audio_path, slot.start + media.LEAD))
            offset = slot.start + media.LEAD
            words = [subtitles.Word(w["w"], w["s"] + offset, w["e"] + offset) for w in json.loads(s.words_json)]
            scene_end = slot.start + slot.length
            srt_cues += subtitles.cues(words, 7, 32 if vertical else 42, scene_end)
            burn_cues += subtitles.cues(words, 3, 16 if vertical else 24, scene_end)
            # Kutu altyazı: örnek kanaldaki gibi tek satırlık kısa gruplar ("TOO LONG TOO LONG").
            line_cues += subtitles.cues(words, 4, 14 if vertical else 20, scene_end)
        effects = [(path, slot.start + sfx.SFX_OFFSET) for s, slot in zip(scenes, slots)
                   if s.sfx and (path := sfx.path_for(s.sfx))]
        media.build_voice_track(voice_parts, total, work / "ses_izi.wav", work,
                                effects, _float(settings["sfx_volume"], 0.5))

        srt_text = subtitles.srt(srt_cues)
        ass = None
        if wf.subtitle_style == "kelime":
            ass = work / "altyazi.ass"
            ass.write_text(subtitles.ass_word_by_word(burn_cues, width, height, wf.language or "tr"), encoding="utf-8")
        elif wf.subtitle_style == "klasik":
            ass = work / "altyazi.ass"
            ass.write_text(subtitles.ass_classic(srt_cues, width, height), encoding="utf-8")
        elif wf.subtitle_style == "kutu":
            ass = work / "altyazi.ass"
            tags = [subtitles.Overlay(sl.start, sl.start + sl.length, s.tag) for s, sl in zip(scenes, slots) if s.tag]
            badge = f"{wf.english_level} LEVEL" if wf.content_type == "ingilizce" else ""
            ass.write_text(
                subtitles.ass_box(line_cues, width, height, settings["brand_color"], badge, tags, total,
                                  language=wf.language or "en"), encoding="utf-8"
            )

        music_path = upload_path(v.music_path)
        if not music_path:
            raise media.MediaError("Onaylı müzik dosyası bulunamadı; müzik adımında yeniden ata")
        clips = [UPLOAD_DIR / s.clip_path for s in scenes]
        if shot_mode(wf):
            clips = self.fast_cuts(wf, scenes, clips, work, width, height, _float(settings["fast_cut_seconds"], 0))
        final = work / "final.mp4"
        media.compose(
            media.Final(
                clips=clips,
                starts=[slot.start for slot in slots],
                total=total,
                voice=work / "ses_izi.wav",
                music=music_path,
                music_volume=_float(settings["music_volume"], 0.25),
                ass=ass,
                out=final,
                cuts=media.scene_cuts([s.setting for s in scenes], hard=shot_mode(wf)),
                music_stops=media.music_stops([s.setting for s in scenes], [slot.start for slot in slots],
                                              accent_scenes(v, scenes)) if shot_mode(wf) else [],
            ),
            work,
        )
        hook = sum(1 for s in scenes if s.tag == story.TEASER_TAG)
        inserts, extra = self.add_cards(v, wf, final, work, width, height, settings, music_path, scenes, slots, hook)
        if inserts:  # araya giren kartlardan sonraki altyazılar kartlar kadar kayar
            srt_text = subtitles.srt([subtitles.Cue(c.start + d, c.end + d, c.words) for c in srt_cues
                                      for d in [sum(sec for at, sec in inserts if c.start >= at)]])
        self.make_cover(v, wf, scenes, work, width, height, settings)
        folder = self.deliver(v, wf, scenes, work, srt_text)

        with Session(engine) as session:
            v, _, scenes = self.load(session)
            if v.status != "uretiliyor":
                return
            v.output_path = str(folder)
            v.duration_sec = round(total + extra, 3)
            v.status = "tamamlandi"
            v.error = ""
            update_progress(v, scenes, "birlestirme")
            session.add(v)
            session.commit()
            try:
                start_shorts(v, wf)
            except OSError as exc:
                log.warning("Short'lar kesilemedi: %s", exc)

    def add_cards(self, v: Video, wf: Workflow, final: Path, work: Path, width: int, height: int, settings: dict,
                  music: Path | None, scenes: list[Scene], slots: list[media.Slot],
                  hook: int) -> tuple[list[tuple[float, float]], float]:
        """İngilizce öğrenme videosuna Remotion kartları: kanca -> açılış kartı -> hikaye (arada Sıra sende ve
        Dur ve düşün kartları) -> normal hızda tekrar -> mini test -> kelime kartı -> kapanış (oylama).
        (araya giren kartlar: [(final videodaki an, süre)], eklenen toplam süre) döner; altyazı buna göre kayar.
        Kart yapılamazsa video kartsız kalır."""
        if wf.content_type != "ingilizce" or settings["intro_cards"] != "true" or not cards.installed():
            return [], 0.0
        extra = scenario.engagement(v.manual_story) if v.story_mode == "senaryo" else scenario.engagement("")
        props = {
            "title": v.title or v.topic, "level": wf.english_level or "A2",
            "channel": thumbs.channel_name(wf), "color": settings["brand_color"],
            "words": cards.vocabulary(v.manual_story) if v.story_mode == "senaryo" else [],
            "width": width, "height": height,
            "vote": extra["vote"], "next_hook": extra["next_hook"], "quiz": extra["quiz"],
        }
        hook_end = slots[hook].start if 0 < hook < len(slots) else 0.0
        folder = work / "kartlar"
        folder.mkdir(parents=True, exist_ok=True)

        def end_of(n: int) -> float:  # senaryodaki n. çekimin final videodaki bitişi (kanca çekimleri başta)
            slot = slots[hook + n - 1]
            return slot.start + slot.length

        try:
            intro, outro, words = folder / "acilis.mp4", folder / "kapanis.mp4", folder / "kelimeler.mp4"
            opening = settings["opening"] == "true"
            if opening:
                cards.render("Acilis", props, intro)
            cards.render("Kapanis", props, outro)
            if props["words"]:
                cards.render("KelimeKarti", props, words)
            # Hikaye içindeki duraklar: (an, kart). Aynı çekimde ikisi varsa önce tekrar, sonra soru.
            stops: list[tuple[float, Path]] = []
            for n in extra["repeat"]:
                if hook + n - 1 < len(scenes):
                    at, out = end_of(n), folder / f"tekrar_{n}.mp4"
                    cards.render("SiraSende", {**props, "line": scenes[hook + n - 1].line,
                                               "seconds": cards.repeat_seconds(scenes[hook + n - 1].audio_duration),
                                               "image": cards.still_uri(final, at - 0.1, folder)}, out)
                    stops.append((at, out))
            for n, question in extra["pause"].items():
                if hook + n - 1 < len(scenes):
                    at, out = end_of(n), folder / f"dusun_{n}.mp4"
                    cards.render("DurDusun", {**props, "question": question,
                                              "image": cards.still_uri(final, at - 0.1, folder)}, out)
                    stops.append((at, out))
            stops.sort(key=lambda x: x[0])  # sıralama kararlı: aynı çekimde önce tekrar, sonra soru
            body: list[cards.Piece] = []
            cursor = hook_end
            for at, card in stops:
                body += [(cursor, at), card] if at > cursor else [card]
                cursor = at
            body.append((cursor, None))
            tail: list[cards.Piece] = []
            if extra["replay"] and hook + extra["replay"][1] - 1 < len(slots):
                a, b = extra["replay"]
                title_card = folder / "hizli_tekrar.mp4"
                cards.render("HizliTekrar", props, title_card)
                tail += [title_card, (slots[hook + a - 1].start, end_of(b), cards.REPLAY_SPEED)]
            if props["quiz"]:
                cards.render("Quiz", props, folder / "test.mp4")
                tail.append(folder / "test.mp4")
            hook_part = [(0.0, hook_end)] if hook_end > 0 else []
            layout = [*hook_part, *([intro] if opening else []), *body, *tail,
                      *([words] if props["words"] else []), outro]
            wrapped = work / "final_kartli.mp4"
            cards.wrap(final, wrapped, layout, music, _float(settings["music_volume"], 0.25), work)
        except (cards.CardError, media.MediaError) as exc:
            log.warning("Kartlar eklenemedi, video kartsız teslim ediliyor: %s", exc)
            return [], 0.0
        # Short kesici (scripts/short_kes.py) sesi kartsız videodan alır; altyazı zamanları ona göre.
        shutil.copyfile(final, work / "final_kartsiz.mp4")
        wrapped.replace(final)
        inserts = ([(hook_end, media.probe_duration(intro))] if opening else []) + [
            (at, media.probe_duration(card)) for at, card in stops]
        replayed = sum((p[1] - p[0]) / p[2] for p in tail if isinstance(p, tuple))
        return inserts, sum(media.probe_duration(p) for p in layout if isinstance(p, Path)) + replayed

    def fast_cuts(self, wf: Workflow, scenes: list[Scene], clips: list[Path], work: Path, width: int, height: int,
                  every: float) -> list[Path]:
        """Çekim çekim modunda her klibi ~every saniyede bir geniş / yakın / orta kadraja böler (örnek kanal temposu).
        Ek görsel üretmez; biten parça diskte kalır, devam edince yeniden kodlanmaz."""
        if every <= 0:
            return clips
        folder = work / "kesme"
        result = []
        for s, clip in zip(scenes, clips):
            frame = framing(wf, s)
            plan = media.punch_plan(s.clip_duration or 0, every,
                                    media.PUNCH_WIDE if frame == media.WIDE else media.PUNCH_CLOSE, s.order)
            if len(plan) < 2:
                result.append(clip)
                continue
            out = folder / clip.name
            if not out.exists() or out.stat().st_mtime < clip.stat().st_mtime:
                # Geniş klipte konuşana yaklaşılır; zaten kadrajlı klipte konuşan ortadadır.
                fx = focus_x(s) if frame == media.WIDE else 0.5
                media.punch_cuts(clip, out, plan, fx, media.SHOTS["yakin"][1], width, height, folder)
            result.append(out)
            if self.stopped():
                raise Stopped()
        return result

    def make_cover(self, v: Video, wf: Workflow, scenes: list[Scene], work: Path, width: int, height: int,
                   settings: dict) -> None:
        """Öğrenme kanalında yazılı kanal kapağı (kancadaki heyecanlı an); diğerlerinde ilk sahne görseli."""
        if wf.content_type == "ingilizce":
            # Senaryoda kapak fikirleri varsa kapağa özel çizim (thumbs.py); olmazsa eski yazılı kapak.
            try:
                covers = thumbs.make(v, wf, work, settings["brand_color"])
            except (comfy.ComfyError, cards.CardError, media.MediaError, OSError) as exc:
                log.warning("Kapak çizilemedi, sahne görselinden kapak yapılıyor: %s", exc)
                covers = []
            if covers:
                shutil.copyfile(covers[0], work / "kapak.jpg")
                return
            teaser = next((s for s in scenes if s.tag == "LATER IN THIS EPISODE..."), None)
            image = upload_path(teaser.image_path) if teaser else None
            image = image or upload_path(scenes[0].image_path)
            # YouTube kapağı her zaman yatay 1280x720; dikey videoda da aynı boyda.
            media.thumbnail(
                image, work / "kapak.jpg", 1280, 720, "SLOW ENGLISH", v.thumbnail_text or (v.title or v.topic).upper()[:40],
                f"{wf.english_level} LEVEL", settings["brand_color"], work,
            )
            return
        media.cover(upload_path(scenes[0].image_path) or UPLOAD_DIR / scenes[0].image_path, work / "kapak.jpg", width, height)

    def deliver(self, v: Video, wf: Workflow, scenes: list[Scene], work: Path, srt_text: str) -> Path:
        """Çıktı klasörü: final.mp4, kapak, senaryo, başlık/açıklama, altyazı, sahneler ve sesler."""
        base = Path(wf.output_dir) / f"{datetime.now():%Y-%m-%d}_{slug(v.topic)}"
        folder, n = base, 2
        while folder.exists() and Path(v.output_path or "") != folder:
            folder, n = base.with_name(f"{base.name}-{n}"), n + 1
        try:
            (folder / "sahneler").mkdir(parents=True, exist_ok=True)
            (folder / "ses").mkdir(exist_ok=True)
            shutil.copyfile(work / "final.mp4", folder / "final.mp4")
            shutil.copyfile(work / "kapak.jpg", folder / "kapak.jpg")
            for extra in sorted(work.glob("kapak_[0-9].jpg")):  # Test ve Karşılaştır için kapak seçenekleri
                shutil.copyfile(extra, folder / extra.name)
            (folder / "senaryo.txt").write_text(v.script, encoding="utf-8")
            notice = AI_NOTICE.get(wf.language or "tr", AI_NOTICE["tr"])
            publish = (v.publish_text or f"{v.title or v.topic}\n").rstrip("\n")
            if notice not in publish:
                publish += f"\n\n{notice}"
            (folder / "baslik_aciklama.txt").write_text(publish + "\n", encoding="utf-8")
            (folder / "altyazi.srt").write_text(srt_text, encoding="utf-8")
            for s in scenes:
                image = upload_path(s.image_path)
                if image:
                    shutil.copyfile(image, folder / "sahneler" / f"sahne_{s.order:02d}{image.suffix}")
                clip = upload_path(s.clip_path)
                if clip:
                    shutil.copyfile(clip, folder / "sahneler" / f"sahne_{s.order:02d}.mp4")
                audio = upload_path(s.audio_path)
                if audio:
                    shutil.copyfile(audio, folder / "ses" / f"replik_{s.order:02d}.wav")
        except OSError as exc:
            raise OSError(f"Çıktı klasörüne yazılamadı ({folder}): {exc}") from exc
        return folder


def fail(video_id: int, message: str) -> None:
    with Session(engine) as session:
        v = session.get(Video, video_id)
        if v and v.status == "uretiliyor":
            v.status, v.error = "hata", message[:1000]
            v.updated_at = now()
            session.add(v)
            session.commit()


LAPTOP_ACTIVE = ("kuyrukta", "uretiliyor")


def tick() -> bool:
    with Session(engine) as session:
        settings = read_all(session)
        worker = ensure_laptop_worker(session)
        has_work = session.exec(
            select(Video).where(Video.status.in_(LAPTOP_ACTIVE), Video.worker == "laptop")
        ).first() is not None
        reason = power.hold(settings, has_work)
        worker.last_seen = now()
        if reason:
            worker.status = "beklemede"
            session.add(worker)
            session.commit()
            if reason == "oyun" and not power.gpu_released():
                gpu.release_all()
                power.gpu_released(True)
            return False
        power.gpu_released(False)
        # Buluta gönderilen iş bu işçinin kuyruğuna girmez. Yarısı laptopta, yarısı bulutta üretilmez.
        v = session.exec(
            select(Video).where(Video.status == "uretiliyor", Video.worker == "laptop")
        ).first()
        if not v:
            v = session.exec(
                select(Video)
                .where(Video.status == "kuyrukta", Video.worker == "laptop")
                .order_by(Video.updated_at)
            ).first()
            if v:
                v.status, v.error = "uretiliyor", ""
                session.add(v)
        worker.status = "aktif" if v else "bosta"
        session.add(worker)
        session.commit()
        video_id = v.id if v else None
        # Sıradaki video hikaye ya da görsel aşamasındaysa kuyruk bitmiş sayılmaz: görseller üretim bitene kadar
        # bekler (imaging.next_job), o an kapanınca gece üretimi hiç başlamıyordu.
        # Duraklatılan video da bitmiş sayılmaz: "duraklat"a basınca bilgisayar kapanıyordu (1 Kasım, video 14).
        upcoming = session.exec(
            select(Video).where(Video.status.in_(("hikaye_yaziliyor", "duraklatildi")))
        ).first() is not None
        if video_id is None and not cloud_pending(session) and not upcoming and not imaging.drawing_pending(session):
            power.queue_finished(settings)
    if video_id is None:
        return False
    comfy_process.lower_priority()
    power.mark_worked()
    try:
        Job(video_id).step()
    except Stopped:
        pass
    except (voice.VoiceError, media.MediaError, comfy.ComfyError, OSError) as exc:
        fail(video_id, str(exc))
    except Exception as exc:  # işçi asla ölmemeli
        log.exception("Üretim adımı başarısız")
        fail(video_id, f"Beklenmeyen hata: {exc}")
    return True


def cloud_pending(session: Session) -> bool:
    """Buluttan inecek video veya LoRA var mı."""
    return (
        session.exec(select(Video).where(Video.status == "buluta_gonderildi")).first() is not None
        or session.exec(select(Character).where(Character.lora_status == "egitiliyor")).first() is not None
    )


def awake_needed() -> bool:
    """Laptop üretiyorsa, görsel çiziyorsa veya bulut sonucu inecekse Windows uykuya geçmesin."""
    with Session(engine) as session:
        laptop = session.exec(select(Video).where(Video.status.in_(LAPTOP_ACTIVE))).first() is not None
        return laptop or imaging.drawing_pending(session) or cloud_pending(session)


async def run_forever() -> None:
    recover_interrupted()
    try:
        while True:
            worked = False
            try:
                # Adımdan ÖNCE: LTX klipleri tek adımda saatlerce sürüyor; engel adımdan sonra açılınca hiç
                # devreye girmedi ve laptop 10 dk sonra uyudu (27 Ekim 21:03).
                power.keep_awake(await asyncio.to_thread(awake_needed) and power.status()["hold"] != "kapanis")
                worked = await asyncio.to_thread(tick)
            except Exception:
                log.exception("İşçi adımı başarısız")
            await asyncio.sleep(0 if worked else TICK_SECONDS)
    finally:
        power.keep_awake(False)
