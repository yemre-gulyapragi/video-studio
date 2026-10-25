"""Gemini REST istemcisi. Yapılandırılmış (JSON şemalı) çıktı ister.

Ücretsiz katmanda 429 (kota) ve 503 (yoğunluk) sık görülür: aynı modeli kısa
beklemelerle tekrar dener, olmazsa yedek modele geçer.

Sağlayıcı OmniRoute ise (yerel, OpenAI uyumlu yönlendirici) önce onun modelleri
denenir; OmniRoute kapalıysa veya hepsi başarısızsa doğrudan Gemini'ye düşülür.
"""

import base64
import json
import re
import logging
import time
from typing import Callable, NamedTuple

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


class Route(NamedTuple):
    """OmniRoute üzerinden denenecek bir model (ör. gemini/gemini-flash-lite-latest)."""

    url: str
    key: str
    model: str

    def __str__(self) -> str:
        return f"omniroute:{self.model}"


def credentials(settings: dict[str, str]) -> tuple[str, list]:
    """Ayarlardan (gemini anahtarı, denenecek modeller). OmniRoute modelleri doğrudan Gemini'den önce gelir."""
    direct = [settings["gemini_model"], settings["gemini_fallback_model"]]
    if settings.get("llm_provider") != "omniroute":
        return settings["gemini_api_key"], direct
    url = settings.get("omniroute_url", "").rstrip("/")
    names = [m.strip() for m in settings.get("omniroute_models", "").split(",") if m.strip()]
    routes = [Route(url, settings.get("omniroute_api_key", ""), m) for m in names] if url else []
    return settings["gemini_api_key"], routes + direct


def available(api_key: str, models: list) -> bool:
    return bool(api_key) or any(isinstance(m, Route) for m in models)


def _error_message(response: httpx.Response) -> str:
    try:
        return response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return response.text[:300]


def _loads(raw: str) -> dict:
    raw = raw.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", raw, re.S)  # bazı modeller JSON'u kod bloğuna sarar
    if fenced:
        raw = fenced.group(1)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise GeminiError(f"Model geçersiz JSON döndü: {exc}") from exc


def _parse_openai(body: dict) -> dict:
    choices = body.get("choices") or []
    raw = ((choices[0].get("message") or {}).get("content") or "") if choices else ""
    if not raw:
        raise GeminiError("OmniRoute boş yanıt döndü")
    return _loads(raw)


def _post_openai(route: Route, system: str, prompt: str, schema: dict, images: list[bytes], timeout: float):
    content = [{"type": "text", "text": prompt}] + [
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(img).decode()}}
        for img in images
    ]
    headers = {"Authorization": f"Bearer {route.key}"} if route.key else {}
    return httpx.post(
        f"{route.url}/chat/completions",
        headers=headers,
        json={
            "model": route.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "cevap", "schema": schema}},
            "temperature": 0.9,
        },
        timeout=timeout,
    )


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
    """(veri, kullanılan model) döndürür. images: istemden sonra sırayla eklenen JPEG görseller.

    models: Gemini model adları ve/veya OmniRoute Route'ları; sırayla denenir (bkz. credentials).
    """
    if not available(api_key, models):
        raise GeminiError("Gemini API anahtarı yok. API / Motor Ayarları'ndan ekle.")
    if not api_key:
        models = [m for m in models if isinstance(m, Route)]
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
        routed = isinstance(model, Route)
        for attempt, wait in enumerate((0, *BACKOFF_SECONDS)):
            if wait:
                sleep(wait)
            try:
                if routed:
                    response = _post_openai(model, system, prompt, schema, images or [], timeout)
                else:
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
                if routed:
                    break  # OmniRoute kapalı; beklemeden sıradakine geç
                continue
            if response.status_code == 200:
                if not routed:
                    return _parse(response.json()), model
                try:
                    return _parse_openai(response.json()), str(model)
                except (GeminiError, ValueError) as exc:
                    last_error = f"{model}: {exc}"
                    log.warning("Gemini %s deneme %d: %s", model, attempt + 1, last_error)
                    break
            message = _error_message(response)
            last_error = f"{model}: {response.status_code} {message}"
            log.warning("Gemini %s deneme %d: %s", model, attempt + 1, last_error)
            wait_for = retry_after(message)
            if response.status_code == 429 and ("per day" in message.lower() or wait_for > LONG_WAIT_SECONDS):
                # Günlük kota bitti; beklemek işe yaramaz. Model kota yenilenene kadar atlanır.
                _exhausted[model] = clock() + (wait_for or 3600)
                break
            if response.status_code in (401, 403) and not routed:
                raise GeminiError(f"Gemini anahtarı reddedildi: {message}")
            if routed or response.status_code not in RETRY_STATUSES:
                # OmniRoute kendi içinde yeniden dener ve sağlayıcı değiştirir; burada tekrar beklemek süreyi katlar.
                break  # 400/404: bu model olmaz, yedeğe geç
    raise GeminiError(last_error)
