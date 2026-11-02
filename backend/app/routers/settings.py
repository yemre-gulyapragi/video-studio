from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from app.db import get_session
from app.models import Setting

router = APIRouter(prefix="/api/settings", tags=["ayarlar"])

SECRET_KEYS = {"gemini_api_key", "omniroute_api_key", "runpod_api_key", "telegram_bot_token"}

DEFAULTS = {
    "gemini_api_key": "",
    # Flash-Lite önde: resimli istemde ~6 sn; Flash yoğunlukta 2-4 dk bekletiyor (25 Ekim ölçümü).
    "gemini_model": "gemini-flash-lite-latest",
    "gemini_fallback_model": "gemini-flash-latest",
    # omniroute: yerel yönlendirici (localhost:20128) önce denenir, kapalıysa doğrudan Gemini | gemini: yalnız Gemini
    "llm_provider": "omniroute",
    "omniroute_url": "http://127.0.0.1:20128/v1",
    "omniroute_api_key": "",
    "omniroute_models": "gemini/gemini-flash-lite-latest, gemini/gemini-flash-latest",
    "comfyui_url": "http://127.0.0.1:8188",
    "image_model": "flux",  # flux (FLUX.1 Kontext, karakter tutarlı) | sdxl (SDXL + IP-Adapter, hızlı)
    "image_quality": "hizli",  # hizli (SDXL-Lightning 8 adım) | kaliteli (28 adım)
    "ipadapter_weight": "0.5",
    # ltx23 (LTX-2.3, sese göre konuşur; 25 Ekim kararı) | wan_hizli (Wan 2.2 5B + FastWan, 4 adım)
    # | wan (20 adım, yavaş) | ltx (LTX-Video 2B)
    "video_model": "ltx23",
    "voice_exaggeration": "0.5",  # Chatterbox duygu yoğunluğu; sahne duygusuna göre -0.15..+0.25 oynar
    "music_volume": "0.25",  # konuşma yokken müziğin seviyesi; konuşmada ayrıca kısılır
    "brand_color": "#7B1FE8",  # kanal rengi (mor, örnek kanal gibi): kutu altyazı, rozet, kapak
    "fast_cut_seconds": "1.8",
    "sfx_volume": "0.5",  # ses efektlerinin seviyesi (1 = dosyadaki gibi); konuşmanın üstüne eklenir
    "auto_approve": "true",  # hazır senaryoda hikaye, storyboard, müzik onayı ve üretim başlatma otomatik
    "intro_cards": "true",  # İngilizce öğrenme videosuna açılış, kelime ve kapanış kartı (Remotion)  # çekim çekim modunda klip bu aralıkla geniş/yakın/orta kırpılır; 0: kapalı
    # Videonun başı: kanca (LATER IN THIS EPISODE...) ve açılış kartı. 27 Ekim: kullanıcı video doğrudan
    # hikayeyle başlasın istedi; kelime ve kapanış kartı intro_cards ile ayrıca kalır.
    "opening": "false",
    "runpod_api_key": "",
    "runpod_endpoint_id": "",
    "runpod_hourly_usd": "0.69",  # tahmin ve fatura; RunPod fiyatı değişince buradan güncellenir
    "usd_try": "43",
    "cloud_speedup": "6",  # laptop tahminine göre bulut süre tahmini; fatura gerçek süreden
    "cloud_warn_tl": "500",  # aylık uyarı eşiği; aşınca gönderim durmaz
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "default_output_dir": "",
    "background_mode": "false",
    # Arka plan modunda açılınca üretimi durduran programlar (tam ekran uygulamalar ayrıca algılanır).
    "heavy_apps": "blender.exe, Resolve.exe, Adobe Premiere Pro.exe, AfterFX.exe",
    "shutdown_when_done": "false",
    "stop_at_time": "",
    "thermal_break_every": "5",
    "thermal_break_minutes": "3",
}


class SettingsIn(BaseModel):
    values: dict[str, str] = {}
    clear: list[str] = []


def read_all(session: Session) -> dict[str, str]:
    stored = {s.key: s.value for s in session.exec(select(Setting)).all()}
    return {k: stored.get(k, v) for k, v in DEFAULTS.items()}


def public_view(values: dict[str, str]) -> dict:
    return {
        "values": {k: ("" if k in SECRET_KEYS else v) for k, v in values.items()},
        "secret_set": {k: bool(values[k]) for k in SECRET_KEYS},
    }


@router.get("")
def get_settings(session: Session = Depends(get_session)):
    return public_view(read_all(session))


@router.put("")
def put_settings(data: SettingsIn, session: Session = Depends(get_session)):
    updates = {k: v for k, v in data.values.items() if k in DEFAULTS}
    # Boş gelen gizli anahtar "değiştirme" demektir; silmek için clear kullanılır.
    updates = {k: v for k, v in updates.items() if not (k in SECRET_KEYS and v == "")}
    updates.update({k: "" for k in data.clear if k in SECRET_KEYS})
    for key, value in updates.items():
        row = session.get(Setting, key) or Setting(key=key)
        row.value = value.strip()
        session.add(row)
    session.commit()
    return public_view(read_all(session))


@router.post("/telegram/discover")
def discover_telegram(session: Session = Depends(get_session)):
    """Bota yazılmış son sohbetlerin kimliğini döner. Ofseti ilerletmez."""
    from app.telegram_bot import TelegramError, peek_chats

    token = read_all(session)["telegram_bot_token"]
    if not token:
        raise HTTPException(422, "Önce Telegram bot anahtarını kaydet")
    try:
        return {"chats": peek_chats(token)}
    except TelegramError as exc:
        raise HTTPException(502, str(exc)) from exc
