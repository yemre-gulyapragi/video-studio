"""RunPod Serverless giriş noktası.

Laptop `input.package_b64` içinde bir zip gönderir (`manifest.json` + görseller, sesler, müzik).
Bu fonksiyonun döndürdüğü sözlük işin `output` alanına yazılır:

    {
      "duration_sec": 30.0,
      "files": {
        "final.mp4": "<base64>",
        "kapak.jpg": "<base64>",
        "senaryo.txt": "düz metin",
        "baslik_aciklama.txt": "düz metin",
        "altyazi.srt": "düz metin"
      },
      "scenes": [{"order": 1, "clip_b64": "<base64>"}]
    }

Motorlar (ComfyUI, LTX-Video, Chatterbox, MuseTalk) bu dosyada yoktur; onlar uç nokta
imajına kurulur. İmaj hazır değilse iş FAILED sayılır ve laptop işi kendiliğinden almaz.
`handler` fonksiyonunu imajda gerçek üretimle değiştir.
"""

import base64
import io
import json
import zipfile

MANIFEST_VERSION = 1


def handler(job: dict) -> dict:
    raw = (job.get("input") or {}).get("package_b64")
    if not raw:
        return {"error": "Paket yok. İş laptoba alınmadı."}
    try:
        blob = base64.b64decode(raw)
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
    except (ValueError, KeyError, zipfile.BadZipFile, json.JSONDecodeError):
        return {"error": "Paket açılamadı. İş laptoba alınmadı."}
    if manifest.get("version") != MANIFEST_VERSION:
        return {"error": "Paket sürümü desteklenmiyor. İş laptoba alınmadı."}
    return {
        "error": (
            "Bu RunPod imajında video motorları yok. "
            f"İş #{manifest.get('video_id')} laptoba alınmadı; motorlu imaj kurulunca aynı işçide tekrar denenir."
        )
    }
