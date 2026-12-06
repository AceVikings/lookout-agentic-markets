"""Link one private Telegram chat and deliver durable agent notifications."""

import hashlib
import json
import re
import secrets
from datetime import timedelta
from html import escape
from textwrap import shorten
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request as UrlRequest, build_opener

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request
from sqlalchemy import delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .paid_questions import NoRedirect
from .secrets import MAX_ENVELOPE, read_object
from .store import Agent, PersonalTelegramBot, TelegramConnection, TelegramNotice, new_id, now


BOT_TOKEN = re.compile(r"([1-9][0-9]{0,19}):[A-Za-z0-9_-]{25,100}")
BOT_USERNAME = re.compile(r"[A-Za-z0-9_]{5,32}")
BOT_CREDENTIAL_NAME = "TelegramPersonalBotToken"
bot_opener = build_opener(NoRedirect())


def _insert(db, table):
    return (postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert)(table)


def _digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


def bot_request(token, method, payload=None):
    request = UrlRequest(f"https://api.telegram.org/bot{token}/{method}", method="POST",
                         headers={"Content-Type": "application/json"}, data=json.dumps(payload or {}).encode())
    with bot_opener.open(request, timeout=8) as response:
        data = json.loads(response.read(131_073))
    if data.get("ok") is not True:
        raise ValueError("Telegram rejected the request.")
    return data["result"]


def bot_cipher(settings):
    key = settings.lookout_telegram_encryption_key.get_secret_value() or settings.lookout_secrets_key.get_secret_value()
    return Fernet(key.encode("ascii")) if key else None


def migrate_personal_bot_tokens(engine, settings):
    previous = settings.lookout_secrets_key.get_secret_value()
    current = settings.lookout_telegram_encryption_key.get_secret_value()
    if not previous or not current or previous == current:
        return
    legacy = Fernet(previous.encode("ascii"))
    cipher = Fernet(current.encode("ascii"))
    with Session(engine) as db, db.begin():
        for bot in db.scalars(select(PersonalTelegramBot)):
            try:
                token = legacy.decrypt(bot.encrypted_token.encode())
            except InvalidToken:
                continue  # Already migrated or unavailable under the previous key.
            bot.encrypted_token = cipher.encrypt(token).decode()


def install_telegram(app, DB, User):
    settings = app.state.settings
    username = settings.lookout_telegram_bot_username
    secret = settings.lookout_telegram_webhook_secret.get_secret_value()
    available = bool(username and secret)
    cipher = bot_cipher(settings)
    origin = urlsplit(settings.public_api_origin)
    open_secret = app.state.open_sealed_secret
    personal_supported = bool(cipher and open_secret and origin.scheme == "https" and origin.hostname and not origin.username
                              and not origin.query and not origin.fragment and origin.path in ("", "/"))
    path = "/v1/notifications/telegram"

    @app.post(f"{path}/configure", status_code=201)
    async def configure_personal_bot(request: Request, user: User, db: DB):
        if not personal_supported:
            raise HTTPException(503, "Personal Telegram bots are unavailable on this deployment.")
        if db.get(PersonalTelegramBot, user):
            raise HTTPException(409, "Your workspace already has a personal Telegram bot.")
        try:
            data = await read_object(request, MAX_ENVELOPE)
            if not isinstance(data, dict) or data.get("name") != BOT_CREDENTIAL_NAME:
                raise ValueError
            token = open_secret(data).strip()
            match = BOT_TOKEN.fullmatch(token)
            if not match:
                raise ValueError
        except (AttributeError, KeyError, ValueError, TypeError, InvalidTag):
            raise HTTPException(422, "Enter the token that BotFather issued for your bot.") from None

        bot_id = match[1]
        if db.scalar(select(PersonalTelegramBot.owner).where(PersonalTelegramBot.bot_id == bot_id)) is not None:
            raise HTTPException(409, "This bot is already connected to a Lookout workspace.")
        hook_id, hook_secret = new_id(), secrets.token_urlsafe(32)
        try:
            identity = await run_in_threadpool(bot_request, token, "getMe")
            bot_username = identity.get("username", "")
            if identity.get("is_bot") is not True or str(identity.get("id")) != bot_id or not BOT_USERNAME.fullmatch(bot_username):
                raise ValueError
            current_hook = await run_in_threadpool(bot_request, token, "getWebhookInfo")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise HTTPException(422, "Telegram could not verify this bot token.") from None

        base_url = settings.public_api_origin.rstrip("/") + path + "/webhook/"
        current_url = current_hook.get("url", "") if isinstance(current_hook, dict) else ""
        if current_url and not current_url.startswith(base_url):
            raise HTTPException(409, "This bot is already used by another service. Create a dedicated bot for Lookout.")
        db.execute(_insert(db, TelegramConnection).values(owner=user).on_conflict_do_nothing())
        db.add(PersonalTelegramBot(owner=user, bot_id=bot_id, username=bot_username, hook_id=hook_id,
                                  hook_digest=_digest(hook_secret), encrypted_token=cipher.encrypt(token.encode()).decode()))
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "A personal bot is already connected to this workspace or token.") from None
        try:
            result = await run_in_threadpool(bot_request, token, "setWebhook", {
                "url": base_url + hook_id, "secret_token": hook_secret, "allowed_updates": ["message"],
            })
            if result is not True:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            db.rollback()
            raise HTTPException(502, "Telegram could not register the webhook. Try again.") from None
        db.execute(update(TelegramConnection).where(TelegramConnection.owner == user).values(
            chat_id=None, link_hash=None, link_expires=None, last_market_notice=None,
        ))
        db.execute(delete(TelegramNotice).where(TelegramNotice.owner == user))
        db.commit()
        return {"username": bot_username}

    @app.get("/v1/notifications/telegram")
    def status(user: User, db: DB):
        link = db.get(TelegramConnection, user)
        personal = db.get(PersonalTelegramBot, user)
        return {"available": bool(personal or available), "connected": bool(link and link.chat_id),
                "can_configure": personal_supported, "personal": bool(personal),
                "username": personal.username if personal else username or None}

    @app.post("/v1/notifications/telegram/link")
    def start_link(user: User, db: DB):
        personal = db.get(PersonalTelegramBot, user)
        if not personal and not available:
            raise HTTPException(503, "Telegram is not configured for this deployment.")
        db.execute(_insert(db, TelegramConnection).values(owner=user).on_conflict_do_nothing())
        code = secrets.token_urlsafe(32)
        changed = db.execute(update(TelegramConnection).where(
            TelegramConnection.owner == user, TelegramConnection.chat_id.is_(None),
        ).values(link_hash=_digest(code), link_expires=now() + timedelta(minutes=10))).rowcount
        if not changed:
            raise HTTPException(409, "Telegram is already connected.")
        db.commit()
        return {"url": f"https://t.me/{personal.username if personal else username}?start={code}"}

    @app.post("/v1/notifications/telegram/disconnect")
    def disconnect(user: User, db: DB):
        db.execute(update(TelegramConnection).where(TelegramConnection.owner == user).values(
            chat_id=None, link_hash=None, link_expires=None, last_market_notice=None,
        ))
        db.execute(delete(TelegramNotice).where(TelegramNotice.owner == user))
        db.commit()
        return {"connected": False}

    @app.post("/v1/notifications/telegram/test", status_code=202)
    def test_delivery(user: User, db: DB):
        if not available and not db.get(PersonalTelegramBot, user):
            raise HTTPException(503, "Telegram is not configured for this deployment.")
        link = db.get(TelegramConnection, user)
        if not link or not link.chat_id:
            raise HTTPException(409, "Connect a private Telegram chat before sending a test.")
        agent_id = db.scalar(select(Agent.id).where(Agent.owner == user).order_by(Agent.created_at, Agent.id).limit(1))
        if not agent_id:
            raise HTTPException(409, "Create an agent first so the test can link to your workspace.")
        minute = int(now().timestamp()) // 60
        notice_id = f"telegram-test:{_digest(f'{user}:{link.chat_id}:{minute}')}"
        enqueue_notice(db, user, agent_id, notice_id, "Lookout is connected. Your agent alerts will arrive in this chat.")
        db.commit()
        return {"queued": True}

    @app.post("/v1/notifications/telegram/webhook")
    async def webhook(request: Request, db: DB):
        received = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not available or not secrets.compare_digest(received.encode(), secret.encode()):
            raise HTTPException(403, "Invalid webhook.")
        no_personal_bot = ~select(PersonalTelegramBot.owner).where(PersonalTelegramBot.owner == TelegramConnection.owner).exists()
        return await link_chat(request, db, no_personal_bot)

    @app.post("/v1/notifications/telegram/webhook/{hook_id}")
    async def personal_webhook(hook_id: str, request: Request, db: DB):
        bot = db.scalar(select(PersonalTelegramBot).where(PersonalTelegramBot.hook_id == hook_id))
        received = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not bot or not secrets.compare_digest(_digest(received), bot.hook_digest):
            raise HTTPException(403, "Invalid webhook.")
        return await link_chat(request, db, TelegramConnection.owner == bot.owner)

    async def link_chat(request, db, owner_filter):
        payload = await request.json()
        message = payload.get("message", {}) if isinstance(payload, dict) else {}
        if not isinstance(message, dict) or not isinstance(message.get("chat"), dict):
            return {"ok": True}
        chat = message["chat"]
        text = message.get("text")
        code = re.fullmatch(r"/start ([A-Za-z0-9_-]{43})", text) if isinstance(text, str) else None
        if chat.get("type") != "private" or type(chat.get("id")) is not int or not code:
            return {"ok": True}
        try:
            db.execute(update(TelegramConnection).where(
                TelegramConnection.link_hash == _digest(code[1]), TelegramConnection.link_expires > now(),
                TelegramConnection.chat_id.is_(None), owner_filter,
            ).values(chat_id=str(chat["id"]), link_hash=None, link_expires=None))
            db.commit()
        except IntegrityError:
            db.rollback()
        return {"ok": True}


def notification_channels(db, owner, settings):
    connection = db.get(TelegramConnection, owner)
    if not connection or not connection.chat_id:
        return ()
    if db.get(PersonalTelegramBot, owner):
        available = bot_cipher(settings) is not None
    else:
        available = bool(settings.lookout_telegram_bot_token.get_secret_value())
    return ("telegram",) if available else ()


def finding_notice(agent_name: str, finding: str) -> str:
    heading = shorten(agent_name, width=80, placeholder="…")
    body = shorten(finding, width=260, placeholder="…")
    return f"{heading}\n\n{body}"


def enqueue_notice(db, owner, agent_id, notice_id, text, *, market=False):
    connection = db.get(TelegramConnection, owner)
    if not connection or not connection.chat_id:
        return
    if market:
        current = now()
        moved = db.execute(update(TelegramConnection).where(
            TelegramConnection.owner == owner, TelegramConnection.chat_id == connection.chat_id,
            or_(TelegramConnection.last_market_notice.is_(None),
                TelegramConnection.last_market_notice < current - timedelta(minutes=30)),
        ).values(last_market_notice=current).execution_options(synchronize_session=False)).rowcount
        if not moved:
            return
    db.execute(_insert(db, TelegramNotice).values(
        id=notice_id, owner=owner, agent_id=agent_id, chat_id=connection.chat_id, text=text,
    ).on_conflict_do_nothing())


def _notice_message(notice, agent_name, link):
    category = notice.id.partition(":")[0]
    heading = {
        "telegram-test": "Telegram connection confirmed",
        "proposal": "Approval requested",
        "execution": "Transaction update",
    }.get(category, agent_name)
    body = notice.text
    if category == "market":
        saved_heading, separator, finding = body.partition("\n\n")
        if separator:
            heading, body = saved_heading, finding
    action = "Review in Lookout" if category == "proposal" else "Open in Lookout"
    return (f"<b>{escape(heading, quote=False)}</b>\n\n{escape(body, quote=False)}"
            f'\n\n<a href="{escape(link)}">{action}</a>')


def send_message(token, chat_id, text):
    request = UrlRequest(f"https://api.telegram.org/bot{token}/sendMessage", method="POST",
                         headers={"Content-Type": "application/json"},
                         data=json.dumps({"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                                          "link_preview_options": {"is_disabled": True}}).encode())
    try:
        with build_opener().open(request, timeout=8) as response:
            return "sent" if json.load(response).get("ok") is True else "retry"
    except HTTPError as exc:
        return "invalid" if exc.code in (400, 403) else "retry"
    except (URLError, TimeoutError, ValueError):
        return "retry"


def deliver_notice(engine, settings, send=send_message):
    shared_token = settings.lookout_telegram_bot_token.get_secret_value()
    cipher = bot_cipher(settings)
    if not shared_token and not cipher:
        return False
    with Session(engine, expire_on_commit=False) as db, db.begin():
        notice = db.scalar(select(TelegramNotice).where(TelegramNotice.due_at <= now())
                           .order_by(TelegramNotice.due_at, TelegramNotice.id).limit(1))
        if notice is None:
            return False
        attempt = notice.attempts + 1
        claimed = db.execute(update(TelegramNotice).where(
            TelegramNotice.id == notice.id, TelegramNotice.attempts == notice.attempts,
        ).values(attempts=attempt, due_at=now() + timedelta(seconds=30 * 2**attempt))).rowcount
        if not claimed:
            return False
        active = db.get(TelegramConnection, notice.owner)
        personal = db.get(PersonalTelegramBot, notice.owner)
        agent = db.get(Agent, notice.agent_id)
        valid = active and active.chat_id == notice.chat_id and agent and agent.owner == notice.owner
        token = shared_token
        if personal:
            try:
                token = cipher.decrypt(personal.encrypted_token.encode()).decode() if cipher else ""
            except InvalidToken:
                token = ""
    result = "invalid"
    if valid and token:
        link = f"{settings.frontend_origin.rstrip('/')}/app?{urlencode({'agent': notice.agent_id})}"
        result = send(token, notice.chat_id, _notice_message(notice, agent.name, link))
    if result != "retry" or attempt >= 5:
        with Session(engine) as db, db.begin():
            db.execute(delete(TelegramNotice).where(TelegramNotice.id == notice.id, TelegramNotice.attempts == attempt))
    return True
