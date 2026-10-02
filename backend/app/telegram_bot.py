"""Telegram hikaye onayı. Yalnızca laptop açıkken çalışır; 7/24 sunucu yoktur.

Onay 1: onayla, yeniden yaz, ya da mesajı notla yanıtla.
Storyboard, müzik ve yeni konu bu bottan yapılmaz. Başka sohbetlere cevap verilmez.
"""

import logging
import re

import httpx
from fastapi import HTTPException
from sqlmodel import Session, select

from app.db import engine
from app.models import Setting, Video, now
from app.routers.settings import read_all

log = logging.getLogger("videostudio.telegram")

POLL_SECONDS = 3.0
OFFSET_KEY = "telegram_update_offset"
CHAT_RE = re.compile(r"-?\d+")
ONLY_STORY = "Yalnızca hikaye onayı var. Storyboard, müzik ve yeni konu uygulamadan yapılır."


class TelegramError(Exception):
    pass


def call(token: str, method: str, payload: dict | None = None) -> dict:
    """Telegram Bot API. Testler bu fonksiyonu değiştirir. Adres günlüğe yazılmaz."""
    response = httpx.post(f"https://api.telegram.org/bot{token}/{method}", json=payload or {}, timeout=30)
    try:
        data = response.json()
    except ValueError as exc:
        raise TelegramError(f"Telegram yanıtı okunamadı ({response.status_code})") from exc
    if not data.get("ok"):
        raise TelegramError(str(data.get("description") or "Telegram isteği başarısız")[:300])
    return data


def _offset(session: Session) -> int:
    row = session.get(Setting, OFFSET_KEY)
    try:
        return int(row.value) if row and row.value else 0
    except ValueError:
        return 0


def _set_offset(session: Session, value: int) -> None:
    row = session.get(Setting, OFFSET_KEY) or Setting(key=OFFSET_KEY)
    row.value = str(value)
    session.add(row)


def close_card(message_id: int) -> None:
    """Onay düğmelerini kaldırır. Telegram kapalıysa veya mesaj yoksa bir şey yapmaz."""
    if not message_id:
        return
    with Session(engine) as session:
        settings = read_all(session)
    token, chat = settings["telegram_bot_token"], settings["telegram_chat_id"].strip()
    if not token or not CHAT_RE.fullmatch(chat):
        return
    try:
        call(token, "editMessageReplyMarkup", {
            "chat_id": chat,
            "message_id": message_id,
            "reply_markup": {"inline_keyboard": []},
        })
    except TelegramError:
        log.warning("Telegram düğmeleri kaldırılamadı")


def story_text(video: Video, workflow_name: str) -> str:
    lines = [f"Hikaye onayı — {workflow_name}", f"Konu: {video.topic or '-'}"]
    if video.title:
        lines.append(f"Başlık: {video.title}")
    if video.story_summary:
        lines.append(video.story_summary)
    lines.append("")
    body = "\n".join(lines)
    script = (video.script or "").strip()
    room = 3600 - len(body)
    if len(script) > room:
        script = script[: max(room, 0)] + "…"
    return (
        f"{body}{script}\n\n"
        "Onayla, yeniden yaz, ya da bu mesajı bir notla yanıtla.\n"
        "Storyboard, müzik ve yeni konu yalnızca uygulamada."
    )[:4000]


def _keyboard(video_id: int) -> dict:
    return {"inline_keyboard": [[
        {"text": "Onayla", "callback_data": f"a:{video_id}"},
        {"text": "Yeniden yaz", "callback_data": f"r:{video_id}"},
    ]]}


def send_pending(session: Session, token: str, chat: str) -> None:
    from app.models import Workflow

    video = session.exec(
        select(Video).where(Video.status == "hikaye_onayi", Video.telegram_message_id == 0).order_by(Video.updated_at)
    ).first()
    if not video:
        return
    wf = session.get(Workflow, video.workflow_id)
    try:
        result = call(token, "sendMessage", {
            "chat_id": chat,
            "text": story_text(video, wf.name if wf else ""),
            "reply_markup": _keyboard(video.id),
        })
    except TelegramError:
        log.warning("Hikaye onayı Telegram'a gönderilemedi")
        return
    message_id = (result.get("result") or {}).get("message_id")
    if not message_id:
        return
    video.telegram_message_id = int(message_id)
    video.updated_at = now()
    session.add(video)
    session.commit()


def peek_chats(token: str) -> list[dict]:
    """Son güncellemelerdeki sohbetler. Ofseti ilerletmez; bot henüz bunları işleyebilir."""
    data = call(token, "getUpdates", {"timeout": 0})
    found: dict[str, str] = {}
    for update in data.get("result") or []:
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat") or {}
        if "id" not in chat:
            continue
        name = chat.get("title") or chat.get("username") or chat.get("first_name") or ""
        found[str(chat["id"])] = name
    return [{"id": i, "name": n} for i, n in found.items()]


def _answer(token: str, callback_id: str, text: str) -> None:
    try:
        call(token, "answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:180]})
    except TelegramError:
        log.warning("Telegram geri bildirimi gönderilemedi")


def _reply(token: str, chat: str, text: str) -> None:
    try:
        call(token, "sendMessage", {"chat_id": chat, "text": text[:500]})
    except TelegramError:
        log.warning("Telegram yanıtı gönderilemedi")


def _act(video_id: int, note: str | None) -> str:
    """Onaylar (note is None) veya notla yeniden yazdırır. Kullanıcıya gösterilecek kısa sonuç."""
    from app.routers.videos import RewriteIn, approve_story, rewrite_story

    with Session(engine) as session:
        try:
            if note is None:
                approve_story(video_id, session)
                return "Onaylandı."
            rewrite_story(video_id, RewriteIn(note=note), session)
            return "Yeniden yazılıyor."
        except HTTPException as exc:
            detail = exc.detail
            return detail if isinstance(detail, str) else "Bu hikaye artık onay aşamasında değil."


def handle_update(token: str, chat: str, update: dict) -> None:
    callback = update.get("callback_query")
    if callback:
        origin = str((callback.get("message") or {}).get("chat", {}).get("id", ""))
        if origin != chat:
            return
        data = str(callback.get("data") or "")
        kind, _, raw_id = data.partition(":")
        if kind not in ("a", "r") or not raw_id.isdigit():
            _answer(token, callback.get("id", ""), ONLY_STORY)
            return
        text = _act(int(raw_id), None if kind == "a" else "")
        _answer(token, str(callback.get("id") or ""), text)
        return

    message = update.get("message") or {}
    if not message or message.get("from", {}).get("is_bot"):
        return
    if str(message.get("chat", {}).get("id", "")) != chat:
        return
    reply = message.get("reply_to_message") or {}
    text = (message.get("text") or "").strip()
    if reply.get("message_id") and text and not text.startswith("/"):
        with Session(engine) as session:
            video = session.exec(select(Video).where(Video.telegram_message_id == int(reply["message_id"]))).first()
            video_id = video.id if video and video.status == "hikaye_onayi" else None
        if video_id:
            result = _act(video_id, text)
            _reply(token, chat, result)
            return
    if text.startswith("/") or text:
        _reply(token, chat, ONLY_STORY)


def tick() -> bool:
    with Session(engine) as session:
        settings = read_all(session)
        token = settings["telegram_bot_token"]
        chat = settings["telegram_chat_id"].strip()
        if not token or not CHAT_RE.fullmatch(chat):
            return False
        send_pending(session, token, chat)
        offset = _offset(session)
    try:
        data = call(token, "getUpdates", {"offset": offset, "timeout": 0})
    except TelegramError:
        log.warning("Telegram güncellemeleri alınamadı")
        return False
    updates = data.get("result") or []
    last = offset
    for update in updates:
        last = int(update["update_id"]) + 1
        try:
            handle_update(token, chat, update)
        except Exception:
            log.exception("Telegram güncellemesi işlenemedi")
    if updates:
        with Session(engine) as session:
            _set_offset(session, last)
            session.commit()
    return bool(updates)


async def run_forever() -> None:
    import asyncio

    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            log.exception("Telegram adımı başarısız")
        await asyncio.sleep(POLL_SECONDS)
