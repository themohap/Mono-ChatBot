"""
Multi-business support (Step 5).

businesses.json lists every client and their configured WhatsApp, Instagram,
Messenger, and Telegram accounts. Adding a client = adding one entry + creating
their Sheet. No code.

Secrets (access tokens) are NOT stored in businesses.json: the entry names an
environment variable instead (e.g. "whatsapp_token_env": "WA_TOKEN_LAMSA").
"""

import logging
import os
from datetime import datetime, timedelta, timezone

from channels import InstagramClient, MessengerClient, TelegramClient, WhatsAppClient
from engine import Bot, to_whatsapp_id
from storage import build_storage, load_json

log = logging.getLogger("appointment_bot.registry")


def cairo_now():
    """Current Cairo wall-clock time (naive datetime). Slots and reminders use this."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Africa/Cairo")).replace(tzinfo=None)
    except Exception:  # tzdata missing (common on Windows): pip install tzdata
        log.warning("Africa/Cairo timezone data not found; using UTC+2. Run: pip install tzdata")
        return datetime.now(timezone(timedelta(hours=2))).replace(tzinfo=None)


class Business:
    """One client: their bot (settings + bookings) and their channel clients."""

    def __init__(self, cfg, bot, wa=None, ig=None, messenger=None, telegram=None,
                 telegram_webhook_secret=None):
        self.id, self.cfg, self.bot = cfg["id"], cfg, bot
        self.wa, self.ig, self.messenger, self.telegram = wa, ig, messenger, telegram
        self.telegram_webhook_secret = telegram_webhook_secret

    def deliver(self, channel, to, recipient, text, lang):
        """Send one engine reply: to the customer on their channel, or an alert to the owner."""
        if recipient == "owner":
            return self.send_owner_alert(text)
        client = {"whatsapp": self.wa, "instagram": self.ig,
                  "messenger": self.messenger, "telegram": self.telegram}.get(channel)
        if client is None:
            log.error("Business %s has no %s client configured", self.id, channel)
            return False
        return client.send_rendered(to, text, list_button=self.bot.t(lang, "list_button"))

    def send_owner_alert(self, text):
        """
        Owner alerts always go to the owner's WhatsApp. If the owner has not messaged
        the business number in the last 24h, WhatsApp only allows an approved template,
        so set "owner_alert_template" in businesses.json (one body variable).
        """
        owner = (self.bot.s.get("owner_phone") or "").strip()
        if not owner or self.wa is None:
            log.warning("Business %s: no owner_phone or no WhatsApp client; alert not sent", self.id)
            return False
        to = to_whatsapp_id(owner)
        template = self.cfg.get("owner_alert_template")
        if template:
            return self.wa.send_template(to, template, self.cfg.get("owner_alert_template_lang", "ar"), [text])
        return self.wa.send_text(to, text)


class Registry:
    def __init__(self, businesses):
        self.businesses = list(businesses)
        self._index = {}
        for b in self.businesses:
            if b.cfg.get("whatsapp_phone_number_id"):
                self._index[("whatsapp", str(b.cfg["whatsapp_phone_number_id"]))] = b
            if b.cfg.get("instagram_account_id"):
                self._index[("instagram", str(b.cfg["instagram_account_id"]))] = b
            if b.cfg.get("messenger_page_id"):
                self._index[("messenger", str(b.cfg["messenger_page_id"]))] = b
            if b.telegram and b.telegram_webhook_secret:
                self._index[("telegram", b.id)] = b

    def find(self, channel, account_id):
        return self._index.get((channel, str(account_id)))

    @classmethod
    def from_file(cls, path, http=None, now_fn=cairo_now, environ=None):
        environ = os.environ if environ is None else environ
        config = load_json(path)
        if not config:
            raise FileNotFoundError(f"{path} not found. Copy businesses.example.json to businesses.json.")
        version = config.get("graph_version") or environ.get("GRAPH_VERSION")
        extra = {"api_version": version} if version else {}
        businesses = []
        for cfg in config["businesses"]:
            bot = Bot(build_storage(cfg["storage"]), now_fn=now_fn)
            wa = ig = messenger = telegram = telegram_webhook_secret = None
            if cfg.get("whatsapp_phone_number_id"):
                token = environ.get(cfg.get("whatsapp_token_env", ""))
                if token:
                    wa = WhatsAppClient(cfg["whatsapp_phone_number_id"], token, http=http, **extra)
                else:
                    log.error("Business %s: env var %s is not set; WhatsApp sending disabled",
                              cfg["id"], cfg.get("whatsapp_token_env"))
            if cfg.get("instagram_account_id"):
                token = environ.get(cfg.get("instagram_token_env", ""))
                if token:
                    ig = InstagramClient(cfg["instagram_account_id"], token, http=http, **extra)
                else:
                    log.error("Business %s: env var %s is not set; Instagram sending disabled",
                              cfg["id"], cfg.get("instagram_token_env"))
            if cfg.get("messenger_page_id"):
                token = environ.get(cfg.get("messenger_token_env", ""))
                if token:
                    messenger = MessengerClient(cfg["messenger_page_id"], token,
                                                http=http, **extra)
                else:
                    log.error("Business %s: env var %s is not set; Messenger sending disabled",
                              cfg["id"], cfg.get("messenger_token_env"))
            if cfg.get("telegram_token_env"):
                token = environ.get(cfg["telegram_token_env"])
                secret_env = cfg.get("telegram_webhook_secret_env", "")
                telegram_webhook_secret = environ.get(secret_env) if secret_env else None
                if token:
                    telegram = TelegramClient(token, http=http)
                    if not telegram_webhook_secret:
                        log.error("Business %s: Telegram webhook secret is missing; receiving disabled",
                                  cfg["id"])
                else:
                    log.error("Business %s: env var %s is not set; Telegram disabled",
                              cfg["id"], cfg["telegram_token_env"])
            businesses.append(Business(cfg, bot, wa, ig, messenger, telegram,
                                       telegram_webhook_secret))
        return cls(businesses)
