"""Dudak senkronu ve ağız hareketi (engines/voice/venv içinde çalışır; uygulamanın kodunu import etmez).

Komut:
  lipsync <job.json>  her klipte konuşan karakterin ağzını repliğe göre oynatır; her klip bitince sonucu yazar

Modlar:
  musetalk  gerçekçi tarz: MuseTalk 1.5 yüzün alt yarısını sesten yeniden çizer
  mouth     anime ve 3D: sesin şiddetine göre basit ağız aç-kapa (kendi kodumuz)

Yüz YuNet ile kare kare bulunur. MuseTalk'un kendi hazırlığındaki DWPose, S3FD ve yüz ayrıştırıcı
kullanılmaz; kırpma YuNet noktalarından, karıştırma maskesi yüz geometrisinden çıkarılır.
Çizgi ve hayvan karakterlerde YuNet'in kutusu iş görür ama noktaları güvenilmez; ağız, kutunun alt
yarısındaki ince-geniş koyu çizgiden bulunur, kaçırılan kısa aralıklar komşu karelerden doldurulur.
Lisanslar: MuseTalk MIT, sd-vae-ft-mse MIT, whisper-tiny Apache 2.0, YuNet MIT.
Sonuçlar voice_runner gibi stdout'a "@@ " önekli JSON satırları olarak yazılır.
"""

import json
import math
import subprocess
import sys
import traceback
from collections.abc import Callable
from pathlib import Path

import numpy as np

from voice_runner import emit, log, model_dir, with_memory_retry

FACE = 256  # MuseTalk'un çalıştığı yüz boyutu
DETECT_SIDE = 640  # yüz bulma bu boyuta küçültülmüş karede yapılır
RAMP = 4  # konuşma başında ve sonunda kaç karede yumuşak geçiş
BATCH = 8
MIN_FACE_SHARE = 0.3  # konuşma karelerinin bu kadarında yüz yoksa klip olduğu gibi kalır
SR = 16000


class FaceTracker:
    """En büyük yüzü izler; bir iki karelik kaçırmada son konumu tutar, titreme olmasın diye yumuşatır."""

    def __init__(self, threshold: float, pick: str = "size", sides: tuple[int, ...] = (DETECT_SIDE,)):
        import cv2

        self.sides = sides
        model = model_dir("face") / "face_detection_yunet_2023mar.onnx"
        self.detector = cv2.FaceDetectorYN.create(str(model), "", (320, 320), threshold, 0.3, 50)
        # size: en büyük yüz (gerçek insan); score: en emin bulgu (çizgi karakterde kuyruk/kulak da yüz sanılabiliyor)
        self.key = (lambda f: f[14]) if pick == "score" else (lambda f: f[2] * f[3])
        self.face: np.ndarray | None = None
        self.missed = 0

    def detect(self, frame: np.ndarray, verify: Callable[[np.ndarray], bool] = lambda f: True) -> np.ndarray | None:
        """Tek karede yüz: x, y, w, h, sağ göz, sol göz, burun, ağzın sağ ve sol köşesi, skor (tam boy koordinat).

        Boyutlar sırayla denenir (yakın planda küçük, geniş planda büyük kare iyi); verify'dan geçen ilk yüz döner.
        """
        import cv2

        h, w = frame.shape[:2]
        for side in self.sides:
            scale = min(1.0, side / max(h, w))
            small = cv2.resize(frame, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else frame
            self.detector.setInputSize((small.shape[1], small.shape[0]))
            _, faces = self.detector.detect(small)
            if faces is None or len(faces) == 0:
                continue
            face = max(faces, key=self.key)[:15].astype(np.float64)
            face[:14] /= scale
            if verify(face):
                return face
        return None

    def __call__(self, frame: np.ndarray) -> np.ndarray | None:
        face = self.detect(frame)
        if face is None:
            self.missed += 1
            if self.missed > 6:
                self.face = None
            return self.face
        self.missed = 0
        self.face = face if self.face is None else self.face * 0.4 + face * 0.6
        return self.face


def load_audio(path: str, start: float, frames: int, fps: float) -> np.ndarray:
    """Repliği klibin zamanına yerleştirir: başta start saniye sessizlik, sonu klip boyuna kadar sessiz."""
    import librosa

    voice, _ = librosa.load(path, sr=SR, mono=True)
    total = max(int(math.ceil(frames / fps * SR)), int(start * SR) + len(voice))
    audio = np.zeros(total, dtype=np.float32)
    at = int(round(start * SR))
    audio[at:at + len(voice)] = voice[: total - at]
    return audio


def frame_loudness(audio: np.ndarray, frames: int, fps: float) -> np.ndarray:
    hop = SR / fps
    rms = np.zeros(frames)
    for i in range(frames):
        chunk = audio[int(i * hop):int((i + 1) * hop)]
        rms[i] = float(np.sqrt(np.mean(chunk ** 2))) if chunk.size else 0.0
    return rms


def writer(ffmpeg: str, out: Path, width: int, height: int, fps: float) -> subprocess.Popen:
    out.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
         "-s", f"{width}x{height}", "-r", f"{fps}", "-i", "-", "-an", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "18", "-pix_fmt", "yuv420p", str(out)],
        stdin=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def lower_face_mask(width: int, height: int, half: float) -> np.ndarray:
    """Yüz kutusunda burun hizasının altındaki ağız-çene bölgesi; kenarları yumuşak."""
    import cv2

    mask = np.zeros((height, width), dtype=np.float32)
    below = height - half
    center = (round(width / 2), round(half + below * 0.5))
    axes = (max(round(width * 0.42), 1), max(round(below * 0.6), 1))
    cv2.ellipse(mask, center, axes, 0, 0, 360, 1.0, -1)
    mask[: max(int(half) - 2, 0)] = 0
    k = max(int(width * 0.12) // 2 * 2 + 1, 3)
    return cv2.GaussianBlur(mask, (k, k), 0)


class MuseTalk:
    def __init__(self, device: str):
        import torch
        from diffusers import AutoencoderKL, UNet2DConditionModel
        from transformers import WhisperFeatureExtractor, WhisperModel

        self.torch = torch
        self.device = device
        self.dtype = torch.float16 if device == "cuda" else torch.float32
        folder = model_dir("musetalk") / "musetalkV15"
        config = json.loads((folder / "musetalk.json").read_text(encoding="utf-8"))

        def load_unet():
            state = torch.load(folder / "unet.pth", map_location="cpu", weights_only=True)
            with torch.device("meta"):
                unet = UNet2DConditionModel(**config)
            unet.load_state_dict(state, assign=True)
            return unet

        self.unet = with_memory_retry(load_unet).to(self.device, self.dtype).eval()
        self.vae = AutoencoderKL.from_pretrained(str(model_dir("musetalk_vae"))).to(self.device, self.dtype).eval()
        self.scale = self.vae.config.scaling_factor
        audio_dir = str(model_dir("musetalk_audio"))
        self.features = WhisperFeatureExtractor.from_pretrained(audio_dir)
        self.whisper = WhisperModel.from_pretrained(audio_dir).to(self.device, self.dtype).eval()
        self.pe = self._positional(384, 64).to(self.device, self.dtype)

    def _positional(self, d_model: int, length: int):
        torch = self.torch
        pe = torch.zeros(length, d_model)
        position = torch.arange(0, length, dtype=torch.float).unsqueeze(1)
        div = torch.exp(torch.arange(0, d_model, 2).float() * (-math.log(10000.0) / d_model))
        pe[:, 0::2] = torch.sin(position * div)
        pe[:, 1::2] = torch.cos(position * div)
        return pe.unsqueeze(0)

    def audio_windows(self, audio: np.ndarray, frames: int, fps: float):
        """MuseTalk'un ses penceresi: Whisper kodlayıcısının tüm katmanları, kare başına 10 adım (±2 kare)."""
        torch = self.torch
        with torch.no_grad():
            parts = []
            for i in range(0, len(audio), 30 * SR):
                inp = self.features(audio[i:i + 30 * SR], sampling_rate=SR, return_tensors="pt").input_features
                hidden = self.whisper.encoder(inp.to(self.device, self.dtype), output_hidden_states=True).hidden_states
                parts.append(torch.stack(hidden, dim=2))
            feats = torch.cat(parts, dim=1)[:, : int(len(audio) / SR * 50)]
            step = 50 / fps
            pad = math.ceil(step)
            feats = torch.cat([torch.zeros_like(feats[:, : pad * 2]), feats, torch.zeros_like(feats[:, : pad * 6 + 10])], 1)
            windows = [feats[:, int(i * step): int(i * step) + 10] for i in range(frames)]
            out = torch.cat(windows, dim=0)  # kare, 10, katman, 384
            return out.reshape(frames, -1, out.shape[-1])

    def render(self, crops: list[np.ndarray], audio) -> list[np.ndarray]:
        torch = self.torch
        with torch.no_grad():
            x = torch.from_numpy(np.stack(crops)[..., ::-1].copy()).to(self.device).permute(0, 3, 1, 2).float() / 255
            masked = x.clone()
            masked[:, :, FACE // 2:, :] = 0
            ref = self.vae.encode((x * 2 - 1).to(self.dtype)).latent_dist.mode() * self.scale
            low = self.vae.encode((masked * 2 - 1).to(self.dtype)).latent_dist.mode() * self.scale
            cond = audio.to(self.device, self.dtype)
            cond = cond + self.pe[:, : cond.shape[1]]
            t = torch.tensor([0], device=self.device)
            pred = self.unet(torch.cat([low, ref], dim=1), t, encoder_hidden_states=cond).sample
            image = self.vae.decode(pred / self.scale).sample
            image = ((image.float() / 2 + 0.5).clamp(0, 1) * 255).round().byte()
            return [f[..., ::-1].copy() for f in image.permute(0, 2, 3, 1).cpu().numpy()]


def musetalk_box(face: np.ndarray, width: int, height: int) -> tuple[int, int, int, int, float] | None:
    """MuseTalk'un kırpması: yüz genişliği, burun ortasına göre simetrik dikey aralık, altta çene payı."""
    x, y, w, h = face[:4]
    eye_y = (face[5] + face[7]) / 2
    half = eye_y + (face[9] - eye_y) * 2 / 3
    chin = y + h
    top = half - (chin - half)
    bottom = chin + 0.05 * h
    x1, y1, x2, y2 = int(max(x, 0)), int(max(top, 0)), int(min(x + w, width)), int(min(bottom, height))
    if x2 - x1 < 24 or y2 - y1 < 24:
        return None
    return x1, y1, x2, y2, half - y1


def paste(frame: np.ndarray, face: np.ndarray, box: tuple, alpha: float) -> None:
    import cv2

    x1, y1, x2, y2, half = box
    w, h = x2 - x1, y2 - y1
    face = cv2.resize(face, (w, h), interpolation=cv2.INTER_LANCZOS4).astype(np.float32)
    mask = lower_face_mask(w, h, half)[..., None] * alpha
    region = frame[y1:y2, x1:x2].astype(np.float32)
    frame[y1:y2, x1:x2] = np.clip(region * (1 - mask) + face * mask, 0, 255).astype(np.uint8)


def landmark_mouth(face: np.ndarray) -> tuple[float, float, float] | None:
    """YuNet çok emin ve noktalar insan yüzü düzenindeyse ağız (merkez x, y, genişlik).

    Hayvan ve çizgi yüzlerde kutu doğru olsa da noktalar alın, göz, yanak gibi yerlere düşebiliyor.
    """
    if face[14] < 0.85:
        return None
    w = face[2]
    rex, rey, lex, ley, nx, ny, rmx, rmy, lmx, lmy = face[4:14]
    eyes = math.hypot(lex - rex, ley - rey)
    mouth_w = math.hypot(lmx - rmx, lmy - rmy)
    eye_y, mouth_y = (rey + ley) / 2, (rmy + lmy) / 2
    if eyes < 0.25 * w or mouth_w < 0.3 * eyes or not (eye_y + 0.2 * eyes < ny < mouth_y - 0.15 * eyes):
        return None
    return (rmx + lmx) / 2, mouth_y, mouth_w


def dark_line_mouth(frame: np.ndarray, face: np.ndarray) -> tuple[float, float, float] | None:
    """Yüz kutusunun alt yarısında, ortada, geniş ve ince koyu çizgi: çizgi film ve 3D karakterlerde ağız."""
    import cv2

    x, y, w, h = face[:4]
    x0, x1 = int(max(x + 0.2 * w, 0)), int(min(x + 0.8 * w, frame.shape[1]))
    y0, y1 = int(max(y + 0.5 * h, 0)), int(min(y + h, frame.shape[0]))
    if x1 - x0 < 16 or y1 - y0 < 16:
        return None
    gray = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    k = max(int(w * 0.07) // 2 * 2 + 1, 3)
    # Siyah şapka: çekirdekten ince koyu yapılar öne çıkar; burun gibi iri lekeler sönükleşir.
    hat = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    _, binary = cv2.threshold(hat, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
    best = None
    for i in range(1, count):
        cx, cy, cw, ch, _ = stats[i]
        mx = x0 + cx + cw / 2
        if cw < 0.12 * w or cw < 2.0 * ch or abs(mx - (x + w / 2)) > 0.15 * w:
            continue
        score = float(hat[labels == i].sum())
        if best is None or score > best[0]:
            best = (score, mx, y0 + cy + ch / 2, float(cw))
    return best[1:] if best else None


def mouth_track(path: str, first: int, last: int, fps: float) -> tuple[dict[int, np.ndarray], float]:
    """Konuşma kareleri için ağız konumu. Bulunamayan kısa aralıklar komşulardan doldurulur.

    Döner: {kare: (x, y, genişlik)}, ağzın doğrudan bulunduğu karelerin payı.
    """
    import cv2

    # Çizgi karakterler geniş planda küçük kalıyor; daha büyük karede ve düşük eşikle aranır.
    tracker = FaceTracker(0.3, pick="score", sides=(DETECT_SIDE, 960))
    cap = cv2.VideoCapture(path)
    found: dict[int, np.ndarray] = {}
    try:
        for i in range(last + 1):
            ok, frame = cap.read()
            if not ok:
                break
            if i < first:
                continue
            mouth = None

            def has_mouth(face: np.ndarray) -> bool:
                nonlocal mouth
                mouth = dark_line_mouth(frame, face) or landmark_mouth(face)
                return mouth is not None

            face = tracker.detect(frame, has_mouth)
            if face is not None:
                found[i] = np.array([*mouth, face[2]], dtype=np.float64)
    finally:
        cap.release()
    span = max(last - max(first, 0) + 1, 1)
    if not found:
        return {}, 0.0
    # Köşede art arda yakalanan küçük "yüzler" (yaprak, kuyruk ucu) ana karakterden çok küçük kalır.
    size = np.median([f[3] for f in found.values()])
    found = {i: f[:3] for i, f in found.items() if f[3] >= 0.5 * size}
    keys = sorted(found)
    # Aykırı kareleri at: komşu karelerin ortancasından uzak düşen bulgu (atkı kenarı, kulak gölgesi).
    clean: dict[int, np.ndarray] = {}
    for n, i in enumerate(keys):
        near = np.array([found[k] for k in keys[max(n - 6, 0):n + 7]])
        median = np.median(near, axis=0)
        if np.hypot(*(found[i][:2] - median[:2])) <= 0.35 * median[2]:
            clean[i] = found[i]
    keys = sorted(clean)
    if not keys:
        return {}, 0.0
    track: dict[int, np.ndarray] = {}
    max_gap, hold = int(1.5 * fps), int(0.5 * fps)
    for i in range(max(first, 0), last + 1):
        if i in clean:
            track[i] = clean[i]
            continue
        before = [k for k in keys if k < i]
        after = [k for k in keys if k > i]
        a, b = (before[-1] if before else None), (after[0] if after else None)
        if a is not None and b is not None and b - a <= max_gap:
            t = (i - a) / (b - a)
            track[i] = clean[a] * (1 - t) + clean[b] * t
        elif a is not None and i - a <= hold:
            track[i] = clean[a]
        elif b is not None and b - i <= hold:
            track[i] = clean[b]
    # Titreme olmasın: konum kısa kayan ortalama; koyu çizginin boyu kareden kareye zıpladığı için
    # genişlik daha uzun pencerenin ortancası.
    smooth = {}
    for i in track:
        near = [track[k] for k in range(i - 3, i + 4) if k in track]
        wide = [track[k][2] for k in range(i - 8, i + 9) if k in track]
        smooth[i] = np.array([*np.mean(near, axis=0)[:2], np.median(wide)])
    return smooth, len(clean) / span


def open_mouth(frame: np.ndarray, mouth: np.ndarray, amount: float) -> None:
    """Basit ağız açma: çene aşağı esner, açılan yer koyu ağız içiyle dolar. Yırtma yok, dikiş görünmez."""
    import cv2

    mx, my, mw = (float(v) for v in mouth)
    gap = amount * 0.3 * mw
    if gap < 1.0:
        return
    H, W = frame.shape[:2]
    x0, x1 = int(max(mx - 0.6 * mw, 0)), int(min(mx + 0.6 * mw, W))
    y0, y1 = int(max(my - 4, 0)), int(min(my + 1.3 * mw, H))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return
    roi = frame[y0:y1, x0:x1]
    xs, ys = np.meshgrid(np.arange(x0, x1, dtype=np.float32), np.arange(y0, y1, dtype=np.float32))
    # Açıklık ortada en geniş, ağız köşelerinde sıfıra iner; üst dudak yerinde kalır, çene aşağı iner.
    opening = gap * np.clip(1 - ((xs - mx) / (0.5 * mw)) ** 2, 0, 1)
    down = np.clip(1 - (ys - my) / (1.3 * mw), 0, 1)
    shift = np.where(ys >= my, opening * down, 0).astype(np.float32)
    warped = cv2.remap(roi, xs - x0, ys - y0 - shift, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    # Kaymanın açtığı boşluk tam olarak ağız içi: koyu, dibe doğru dil rengine döner.
    hole = opening * down
    depth = (ys - my) / np.maximum(hole, 1.0)
    mask = ((ys >= my) & (depth < 1) & (hole >= 1.0)).astype(np.float32)
    k = max(int(mw * 0.03) // 2 * 2 + 1, 3)
    mask = cv2.GaussianBlur(mask, (k, k), 0)[..., None]
    t = np.clip(depth, 0, 1)[..., None]
    dark, tongue = np.array([22, 16, 38], np.float32), np.array([60, 55, 140], np.float32)
    inside = dark * (1 - t * 0.6) + tongue * (t * 0.6)
    roi[:] = np.clip(warped * (1 - mask) + inside * mask, 0, 255).astype(np.uint8)


def process(item: dict, ffmpeg: str, model: MuseTalk | None) -> dict:
    import cv2

    cap = cv2.VideoCapture(item["video"])
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    width, height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    start = float(item["audio_start"])
    audio = load_audio(item["audio"], start, frames, fps)
    speech_end = start + float(item["duration"])
    first, last = int(start * fps) - 1, int(math.ceil(speech_end * fps)) + 1

    musetalk = item["mode"] == "musetalk"
    tracker = FaceTracker(0.6)
    windows = model.audio_windows(audio, frames, fps) if musetalk else None
    mouths: dict[int, np.ndarray] = {}
    if not musetalk:
        mouths, share = mouth_track(item["video"], first, last, fps)
        if share < MIN_FACE_SHARE:
            return {"skipped": True, "note": f"Ağız bulunamadı (konuşma karelerinin %{round(share * 100)}'inde)"}
        loud = frame_loudness(audio, frames, fps)
        speech = loud[max(first, 0):max(last, 1)]
        ref = float(np.percentile(speech[speech > 0], 90)) if np.any(speech > 0) else 1.0
        opening, prev = np.zeros(frames), 0.0
        for i in range(frames):
            target = float(np.clip((loud[i] / max(ref, 1e-6) - 0.12) / 0.75, 0, 1))
            prev = target if target > prev else prev * 0.55
            opening[i] = prev

    out = Path(item["out"])
    tmp = out.with_suffix(".tmp.mp4")
    proc = writer(ffmpeg, tmp, width, height, fps)
    seen, found = 0, 0
    pending: list[tuple[np.ndarray, tuple | None, float, int]] = []

    def flush() -> None:
        jobs = [(n, box) for n, (_, box, _, _) in enumerate(pending) if box is not None]
        if jobs and model is not None:
            crops = []
            for n, box in jobs:
                x1, y1, x2, y2, _ = box
                crops.append(cv2.resize(pending[n][0][y1:y2, x1:x2], (FACE, FACE), interpolation=cv2.INTER_LANCZOS4))
            rendered = model.render(crops, windows[[pending[n][3] for n, _ in jobs]])
            for (n, box), face in zip(jobs, rendered):
                paste(pending[n][0], face, box, pending[n][2])
        for frame, _, _, _ in pending:
            proc.stdin.write(frame.tobytes())
        pending.clear()

    try:
        for i in range(frames):
            ok, frame = cap.read()
            if not ok:
                break
            alpha = float(np.clip(min(i - first, last - i) / RAMP, 0, 1))
            box = None
            if alpha > 0 and not musetalk:
                if i in mouths:
                    open_mouth(frame, mouths[i], opening[i] * alpha)
            elif alpha > 0:
                seen += 1
                face = tracker(frame)
                if face is not None:
                    found += 1
                    box = musetalk_box(face, width, height)
            pending.append((frame, box, alpha, min(i, len(windows) - 1) if musetalk else i))
            boxed = sum(p[1] is not None for p in pending)
            if not musetalk or boxed == 0 or boxed >= BATCH or len(pending) >= 4 * BATCH:
                flush()
        flush()
        proc.stdin.close()
        proc.wait()
    finally:
        cap.release()
        if proc.poll() is None:
            proc.kill()
    if proc.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("FFmpeg klibi yazamadı")
    if not musetalk:
        tmp.replace(out)
        return {"skipped": False, "face_share": round(share, 2)}
    share = found / seen if seen else 0.0
    if share < MIN_FACE_SHARE:
        tmp.unlink(missing_ok=True)
        return {"skipped": True, "note": f"Yüz bulunamadı (konuşma karelerinin %{round(share * 100)}'inde)"}
    tmp.replace(out)
    return {"skipped": False, "face_share": round(share, 2)}


def cmd_lipsync(job: dict) -> None:
    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = None
    if any(i["mode"] == "musetalk" for i in job["items"]):
        model = MuseTalk(device)
        log(f"MuseTalk hazır ({device})")
    for item in job["items"]:
        try:
            emit({"id": item["id"], "ok": True, **process(item, job["ffmpeg"], model)})
        except Exception as exc:  # tek klibin hatası diğerlerini durdurmasın
            log(traceback.format_exc())
            emit({"id": item["id"], "ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]})
        finally:
            if device == "cuda":
                torch.cuda.empty_cache()


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if command != "lipsync":
            raise SystemExit(f"bilinmeyen komut: {command}")
        cmd_lipsync(json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))
    except Exception as exc:
        log(traceback.format_exc())
        emit({"fatal": f"{type(exc).__name__}: {exc}"[:500]})
        sys.exit(1)
    emit({"done": True})


if __name__ == "__main__":
    main()
