"""Video modelinin uydurduğu altyazıyı bulur (engines/voice/venv içinde çalışır, işlemcide).

Komut:
  textcheck <job.json>  her klip için {"id", "ok", "text"} yazar

LTX-Video çocuk animasyonu görsellerinde konuşma olmasa da kareye anlamsız renkli altyazı çizebiliyor.
Örnek karelerde PP-OCRv3 (OpenCV Zoo, Apache 2.0) yazı kutularını bulur. Altyazı sayılan kutu: alt
bölümde, geniş ve yassı, ilk karede (onaylı görselde) yok ve birden çok örnek karede var. Kitap sırtı,
tişört yazısı gibi görselde zaten olan yazılar ilk karede de bulunduğu için sayılmaz.
"""

import json
import sys
import traceback
from pathlib import Path

import numpy as np

from voice_runner import emit, log, model_dir

SIZE = (1024, 576)  # 32'nin katı; dikey klipte çevrilir
SAMPLE = 16  # her kaçıncı kare denetlenir
MIN_FRAMES = 3  # altyazı en az bu kadar örnek karede görünmeli


def detector(width: int, height: int):
    import cv2

    model = cv2.dnn_TextDetectionModel_DB(cv2.dnn.readNet(str(model_dir("text") / "text_detection_en_ppocrv3_2023may.onnx")))
    model.setBinaryThreshold(0.3)
    model.setPolygonThreshold(0.5)
    model.setUnclipRatio(2.0)
    model.setMaxCandidates(200)
    model.setInputSize((width, height))
    model.setInputMean((123.675, 116.28, 103.53))
    model.setInputScale(1.0 / 255.0 / np.array([0.229, 0.224, 0.225]))
    return model


def caption_boxes(model, frame: np.ndarray, size: tuple[int, int]) -> list[tuple[int, int, int, int]]:
    import cv2

    width, height = size
    polys, _ = model.detect(cv2.resize(frame, size, interpolation=cv2.INTER_AREA))
    boxes = [cv2.boundingRect(np.array(p)) for p in polys]
    return [(x, y, w, h) for x, y, w, h in boxes if y + h / 2 >= 0.7 * height and w >= 0.12 * width and w >= 4 * h]


def overlaps(a: tuple, b: tuple) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def has_caption(path: str) -> bool:
    import cv2

    cap = cv2.VideoCapture(path)
    vertical = cap.get(cv2.CAP_PROP_FRAME_HEIGHT) > cap.get(cv2.CAP_PROP_FRAME_WIDTH)
    size = SIZE[::-1] if vertical else SIZE
    model = detector(*size)
    first: list[tuple] | None = None
    hits, index = 0, 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if index % SAMPLE == 0:
                boxes = caption_boxes(model, frame, size)
                if first is None:
                    first = boxes
                elif any(not any(overlaps(b, f) for f in first) for b in boxes):
                    hits += 1
            index += 1
    finally:
        cap.release()
    return hits >= MIN_FRAMES


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if command != "textcheck":
            raise SystemExit(f"bilinmeyen komut: {command}")
        job = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        for item in job["items"]:
            try:
                emit({"id": item["id"], "ok": True, "text": has_caption(item["video"])})
            except Exception as exc:  # tek klibin hatası diğerlerini durdurmasın
                log(traceback.format_exc())
                emit({"id": item["id"], "ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]})
    except Exception as exc:
        log(traceback.format_exc())
        emit({"fatal": f"{type(exc).__name__}: {exc}"[:500]})
        sys.exit(1)
    emit({"done": True})


if __name__ == "__main__":
    main()
