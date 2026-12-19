"""
Webhook server: receives messages from Meta and Telegram.

Run (from this folder, after setting the environment variables in .env.example):
    uvicorn webhook:app_from_env --factory --host 0.0.0.0 --port 8000

Meta calls two things on /webhook:
  GET  - one-time verification when you register the webhook URL
  POST - every incoming customer message (we answer 200 immediately and process in
         the background, because Meta retries if we are slow)

Every POST is checked against Meta's signature (X-Hub-Signature-256, made with your
app secret), so nobody else can send fake messages to the bot.
Telegram sends updates to /telegram/{business_id}, authenticated with its
configured X-Telegram-Bot-Api-Secret-Token header.
"""

import hashlib
import hmac
import json
import logging
import os
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

import reminders
from channels import parse_incoming, parse_telegram
from registry import Registry
from router import Router
from storage import HERE

log = logging.getLogger("appointment_bot.webhook")


def valid_signature(app_secret, raw_body, header):
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def create_app(registry, verify_token, app_secret=None, allow_unsigned=False,
               start_reminders=True, reminder_interval=600):
    if not app_secret and not allow_unsigned:
        raise RuntimeError("META_APP_SECRET is required (or set ALLOW_UNSIGNED=1 for local tests only)")

    router = Router(registry)

    @asynccontextmanager
    async def lifespan(app):
        stop = reminders.start_background(registry, router, reminder_interval) if start_reminders else None
        yield
        if stop:
            stop.set()

    app = FastAPI(title="Appointment Bot", lifespan=lifespan)
    app.state.router = router

    @app.get("/health")
    def health():
        return {"status": "ok", "businesses": [b.id for b in registry.businesses]}

    @app.get("/webhook")
    def verify(request: Request):
        q = request.query_params
        if q.get("hub.mode") == "subscribe" and hmac.compare_digest(
                q.get("hub.verify_token", ""), verify_token):
            return PlainTextResponse(q.get("hub.challenge", ""))
        raise HTTPException(status_code=403, detail="Verification failed")

    @app.post("/webhook")
    async def receive(request: Request, background: BackgroundTasks):
        raw = await request.body()
        if not allow_unsigned and not valid_signature(
                app_secret, raw, request.headers.get("X-Hub-Signature-256")):
            raise HTTPException(status_code=403, detail="Bad signature")
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(status_code=400, detail="Invalid JSON")
        for incoming in parse_incoming(body):
            background.add_task(router.handle, incoming)
        return {"status": "ok"}

    @app.post("/telegram/{business_id}")
    async def receive_telegram(business_id: str, request: Request,
                               background: BackgroundTasks):
        biz = registry.find("telegram", business_id)
        if biz is None or not biz.telegram_webhook_secret:
            raise HTTPException(status_code=404, detail="Telegram bot not configured")
        supplied_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not hmac.compare_digest(supplied_secret, biz.telegram_webhook_secret):
            raise HTTPException(status_code=403, detail="Bad Telegram webhook secret")
        try:
            update = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(status_code=400, detail="Invalid JSON")
        if not isinstance(update, dict):
            raise HTTPException(status_code=400, detail="Invalid Telegram update")
        for incoming in parse_telegram(update, business_id):
            background.add_task(router.handle, incoming)
        return {"status": "ok"}

    return app


def app_from_env():
    """Build the app from environment variables (used by uvicorn --factory)."""
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    registry = Registry.from_file(os.environ.get("BUSINESSES_FILE",
                                                 os.path.join(HERE, "businesses.json")))
    return create_app(registry,
                      verify_token=os.environ["VERIFY_TOKEN"],
                      app_secret=os.environ.get("META_APP_SECRET"),
                      allow_unsigned=os.environ.get("ALLOW_UNSIGNED") == "1")
