"""Gemini REST istemcisi. Yapılandırılmış (JSON şemalı) çıktı ister.

Ücretsiz katmanda 429 (kota) ve 503 (yoğunluk) sık görülür: aynı modeli kısa
beklemelerle tekrar dener, olmazsa yedek modele geçer.
"""

import base64
import json
import re
import logging
import time
from typing import Callable

import httpx

log = logging.getLogger("videostudio.gemini")

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_STATUSES = {429, 500, 502, 503, 504}
BACKOFF_SECONDS = (3, 8)

sleep: Callable[[float], None] = time.sleep
clock: Callable[[], float] = time.time
LONG_WAIT_SECONDS = 120  # Gemini bundan uzun beklemeyi söylüyorsa kota bitmiştir; yeniden denemek boşuna
# Kotası biten model -> yeniden denenebileceği an. Ücretsiz Flash günde ~20 istek; bitince doğrudan yedeğe geçilir.
_exhausted: dict[str, float] = {}


def retry_after(message: str) -> float:
    """Hata metnindeki "retry in 19h25m45s" / "retry in 31.5s" süresi (saniye); yoksa 0."""
    m = re.search(r"retry in\s+((?:\d+h)?(?:\d+m)?(?:[\d.]+s)?)", message)
    if not m or not m.group(1):
        return 0.0
    total = 0.0
    for value, unit in re.findall(r"([\d.]+)([hms])", m.group(1)):
        total += float(value) * {"h": 3600, "m": 60, "s": 1}[unit]
    return total


class GeminiError(Exception):
    pass


def _error_message(response: httpx.Response) -> str:
    try:
        return response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return response.text[:300]


def _parse(body: dict) -> dict:
    candidates = body.get("candidates") or []
    if not candidates:
        reason = (body.get("promptFeedback") or {}).get("blockReason", "bilinmiyor")
        raise GeminiError(f"Gemini yanıt üretmedi (engel: {reason})")
    candidate = candidates[0]
    parts = (candidate.get("content") or {}).get("parts") or []
    raw = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    if not raw:
        raise GeminiError(f"Gemini boş yanıt döndü (bitiş nedeni: {candidate.get('finishReason', '?')})")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise GeminiError(f"Gemini geçersiz JSON döndü: {exc}") from exc


def generate_json(
    api_key: str,
    models: list[str],
    system: str,
    prompt: str,
    schema: dict,
    timeout: float = 180,
    images: list[bytes] | None = None,
) -> tuple[dict, str]:
    """(veri, kullanılan model) döndürür. images: istemden sonra sırayla eklenen JPEG görseller."""
    if not api_key:
        raise GeminiError("Gemini API anahtarı yok. API / Motor Ayarları'ndan ekle.")
    parts = [{"text": prompt}] + [
        {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(img).decode()}} for img in images or []
    ]
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": schema,
            "temperature": 0.9,
        },
    }
    last_error = "Gemini'ye ulaşılamadı"
    candidates = list(dict.fromkeys(m for m in models if m))
    usable = [m for m in candidates if _exhausted.get(m, 0) <= clock()]
    if candidates and not usable:
        hours = max(min(_exhausted[m] for m in candidates) - clock(), 0) / 3600
        raise GeminiError(f"Gemini ücretsiz kotası doldu; yaklaşık {hours:.1f} saat sonra yenilenir.")
    for model in usable:
        for attempt, wait in enumerate((0, *BACKOFF_SECONDS)):
            if wait:
                sleep(wait)
            try:
                response = httpx.post(
                    URL.format(model=model),
                    headers={"x-goog-api-key": api_key},
                    json=payload,
                    timeout=timeout,
                )
            except httpx.TimeoutException:
                # Yoğunlukta model hiç yanıt vermiyor; aynı modeli tekrar beklemek dakikalar kaybettirir, yedeğe geç.
                last_error = f"{model}: {timeout:.0f} sn içinde yanıt vermedi"
                log.warning("Gemini %s deneme %d: %s", model, attempt + 1, last_error)
                break
            except httpx.HTTPError as exc:
                last_error = f"Bağlantı hatası ({model}): {exc}"
                log.warning("Gemini %s deneme %d: %s", model, attempt + 1, last_error)
                continue
            if response.status_code == 200:
                return _parse(response.json()), model
            message = _error_message(response)
            last_error = f"{model}: {response.status_code} {message}"
            log.warning("Gemini %s deneme %d: %s", model, attempt + 1, last_error)
            wait_for = retry_after(message)
            if response.status_code == 429 and ("per day" in message.lower() or wait_for > LONG_WAIT_SECONDS):
                # Günlük kota bitti; beklemek işe yaramaz. Model kota yenilenene kadar atlanır.
                _exhausted[model] = clock() + (wait_for or 3600)
                break
            if response.status_code in (401, 403):
                raise GeminiError(f"Gemini anahtarı reddedildi: {message}")
            if response.status_code not in RETRY_STATUSES:
                break  # 400/404: bu model olmaz, yedeğe geç
    raise GeminiError(last_error)
