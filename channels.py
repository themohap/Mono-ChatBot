"""
Channel layer: talks to Meta (WhatsApp, Instagram and Messenger) and Telegram.

The engine produces plain text with numbered options, e.g.
    "Pick a service:\n1. Haircut - 150\n2. Coloring - 600"
This module turns numbered options into platform-native buttons where supported.
When a customer taps one, we send the number back to the engine, exactly as if
they had typed it. So owners can still edit texts freely.

WhatsApp rules used here (checked against Meta docs, Dec 2026):
  - up to 3 options -> reply buttons (title max 20 chars)
  - 4 to 10 options -> list message (row title max 24 chars, button label max 20)
  - interactive messages only work inside the 24-hour customer-service window;
    anything outside it (reminders, owner alerts) must be an approved TEMPLATE.
Instagram and Messenger: quick replies up to 13 (title max 20 chars), 24-hour
window, no templates. Telegram uses inline keyboards.
"""

import logging
import re
from dataclasses import dataclass
from typing import Optional

log = logging.getLogger("appointment_bot.channels")

GRAPH_VERSION_DEFAULT = "v25.0"     # check developers.facebook.com for the current version
OPTION_RE = re.compile(r"^\s*(\d{1,2})\.\s+(.+?)\s*$")


# ---------------------------------------------------------------- incoming messages

@dataclass
class Incoming:
    channel: str                 # "whatsapp", "instagram", "messenger" or "telegram"
    account_id: str              # Platform account id, or business id for Telegram
    sender: str                  # customer id on the source platform
    message_id: str
    text: str = ""               # what to feed the engine ("2", "hello", ...)
    payload: Optional[str] = None  # reminder button payload like "cancel:12"
    callback_id: Optional[str] = None


def parse_whatsapp(body):
    """Extract customer messages from a WhatsApp webhook payload (ignores delivery statuses)."""
    out = []
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            account = value.get("metadata", {}).get("phone_number_id", "")
            for m in value.get("messages", []):
                kind = m.get("type")
                inc = Incoming("whatsapp", account, m.get("from", ""), m.get("id", ""))
                if kind == "text":
                    inc.text = m["text"].get("body", "")
                elif kind == "interactive":
                    reply = m["interactive"].get("button_reply") or m["interactive"].get("list_reply") or {}
                    inc.text = reply.get("id", "")
                elif kind == "button":                       # tap on a template quick-reply button
                    inc.payload = m["button"].get("payload")
                    inc.text = m["button"].get("text", "")
                # images, voice notes, stickers... -> empty text, the bot just re-asks
                out.append(inc)
    return out


def parse_instagram(body):
    """Extract customer messages from an Instagram webhook payload."""
    out = []
    for entry in body.get("entry", []):
        for ev in entry.get("messaging", []):
            msg = ev.get("message")
            if not msg or msg.get("is_echo"):               # skip messages our own account sent
                continue
            account = ev.get("recipient", {}).get("id") or entry.get("id", "")
            inc = Incoming("instagram", account, ev.get("sender", {}).get("id", ""), msg.get("mid", ""))
            inc.text = (msg.get("quick_reply") or {}).get("payload") or msg.get("text", "")
            out.append(inc)
    return out


def parse_messenger(body):
    """Extract customer messages and postbacks from a Meta Page webhook."""
    out = []
    for entry in body.get("entry", []):
        account = str(entry.get("id", ""))
        for ev in entry.get("messaging", []):
            message = ev.get("message") or {}
            if message.get("is_echo"):
                continue
            sender = str(ev.get("sender", {}).get("id", ""))
            if not sender:
                continue
            inc = Incoming("messenger", account, sender, str(message.get("mid", "")))
            if message.get("quick_reply"):
                inc.text = message["quick_reply"].get("payload", "")
            elif message.get("text") is not None:
                inc.text = message["text"]
            elif ev.get("postback"):
                postback = ev["postback"]
                inc.payload = postback.get("payload")
                inc.text = postback.get("title", "")
            else:
                continue
            out.append(inc)
    return out


def parse_telegram(update, business_id):
    """Extract a private-chat message or inline-keyboard callback from a Bot API update."""
    message = update.get("message") or {}
    callback = update.get("callback_query") or {}
    if callback:
        message = callback.get("message") or {}
    chat = message.get("chat") or {}
    if chat.get("type") != "private" or chat.get("id") is None:
        return []

    sender = str(chat["id"])
    callback_id = str(callback["id"]) if callback.get("id") else None
    update_id = update.get("update_id")
    message_id = str(update_id if update_id is not None else
                     callback.get("id") or message.get("message_id", ""))
    inc = Incoming("telegram", str(business_id), sender, message_id,
                   callback_id=callback_id)
    if callback:
        inc.text = callback.get("data", "")
    elif message.get("text") is not None:
        inc.text = message["text"]
    else:
        return []
    return [inc]


def parse_incoming(body):
    kind = body.get("object")
    if kind == "instagram":
        return parse_instagram(body)
    if kind == "page":
        return parse_messenger(body)
    if kind == "whatsapp_business_account":
        return parse_whatsapp(body)
    return []


# ---------------------------------------------------------------- rendering

def split_options(text):
    """
    Split an engine message into (body, options).
    Options are lines numbered 1., 2., 3. ... in order. Fewer than 2 means no options.
    """
    body, opts = [], []
    for line in text.split("\n"):
        m = OPTION_RE.match(line)
        if m and int(m.group(1)) == len(opts) + 1:
            opts.append((m.group(1), m.group(2)))
        else:
            body.append(line)
    if len(opts) < 2:
        return text, []
    return "\n".join(body).strip(), opts


def clean_param(text):
    """Template parameters may not contain newlines, tabs or long runs of spaces."""
    text = re.sub(r"\s*\n\s*", " | ", str(text).strip())
    return re.sub(r" {2,}", " ", text.replace("\t", " "))


def _cut_bytes(text, limit):
    """Instagram limits message text by bytes (Arabic letters take 2 bytes each)."""
    return text.encode("utf-8")[:limit].decode("utf-8", errors="ignore")


def _short(text, limit):
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ---------------------------------------------------------------- WhatsApp

class WhatsAppClient:
    def __init__(self, phone_number_id, access_token, api_version=GRAPH_VERSION_DEFAULT, http=None):
        import requests
        self.url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
        self.headers = {"Authorization": f"Bearer {access_token}"}
        self.http = http or requests

    def _post(self, payload):
        try:
            r = self.http.post(self.url, json=payload, headers=self.headers, timeout=15)
        except Exception as exc:
            log.error("WhatsApp send failed: %s", exc)
            return False
        if r.status_code >= 400:
            log.error("WhatsApp API error %s: %s", r.status_code, r.text[:500])
            return False
        return True

    def send_text(self, to, body):
        return self._post({"messaging_product": "whatsapp", "to": to, "type": "text",
                           "text": {"body": body[:4096]}})

    def send_rendered(self, to, text, list_button="Choose"):
        """Send an engine message as buttons / list / plain text depending on its options."""
        body, opts = split_options(text)
        body = body or list_button
        if 2 <= len(opts) <= 3:
            interactive = {"type": "button", "body": {"text": body[:1024]},
                           "action": {"buttons": [{"type": "reply",
                                                   "reply": {"id": num, "title": _short(label, 20)}}
                                                  for num, label in opts]}}
        elif 4 <= len(opts) <= 10:
            rows = []
            for num, label in opts:
                row = {"id": num, "title": _short(label, 24)}
                if len(label) > 24:
                    row["description"] = _short(label, 72)
                rows.append(row)
            interactive = {"type": "list", "body": {"text": body[:1024]},
                           "action": {"button": _short(list_button, 20), "sections": [{"rows": rows}]}}
        else:
            return self.send_text(to, text)
        ok = self._post({"messaging_product": "whatsapp", "to": to, "type": "interactive",
                         "interactive": interactive})
        return ok or self.send_text(to, text)      # never leave the customer without an answer

    def send_template(self, to, name, lang_code, body_params=(), quick_reply_payloads=()):
        """Approved template message: the only way to message someone outside the 24h window."""
        components = []
        if body_params:
            components.append({"type": "body", "parameters": [
                {"type": "text", "text": clean_param(p)} for p in body_params]})
        for i, payload in enumerate(quick_reply_payloads):
            components.append({"type": "button", "sub_type": "quick_reply", "index": str(i),
                               "parameters": [{"type": "payload", "payload": payload}]})
        return self._post({"messaging_product": "whatsapp", "to": to, "type": "template",
                           "template": {"name": name, "language": {"code": lang_code},
                                        "components": components}})


# ---------------------------------------------------------------- Instagram

class InstagramClient:
    """
    Instagram messaging (Instagram API with Instagram Login):
    POST {base}/{ig_account_id}/messages with the customer's Instagram-scoped id.
    """

    def __init__(self, account_id, access_token, api_version=GRAPH_VERSION_DEFAULT,
                 base_url="https://graph.instagram.com", http=None):
        import requests
        self.url = f"{base_url}/{api_version}/{account_id}/messages"
        self.headers = {"Authorization": f"Bearer {access_token}"}
        self.http = http or requests

    def _post(self, payload):
        try:
            r = self.http.post(self.url, json=payload, headers=self.headers, timeout=15)
        except Exception as exc:
            log.error("Instagram send failed: %s", exc)
            return False
        if r.status_code >= 400:
            log.error("Instagram API error %s: %s", r.status_code, r.text[:500])
            return False
        return True

    def send_text(self, to, body):
        return self._post({"recipient": {"id": to}, "message": {"text": _cut_bytes(body, 1000)}})

    def send_rendered(self, to, text, list_button=None):
        body, opts = split_options(text)
        if not (2 <= len(opts) <= 13):
            return self.send_text(to, text)
        ok = self._post({"recipient": {"id": to}, "messaging_type": "RESPONSE",
                         "message": {"text": _cut_bytes(body or "...", 1000),
                                     "quick_replies": [{"content_type": "text",
                                                        "title": _short(label, 20), "payload": num}
                                                       for num, label in opts]}})
        return ok or self.send_text(to, text)


class MessengerClient:
    """Meta Messenger Platform client for a Facebook Page."""

    def __init__(self, page_id, access_token, api_version=GRAPH_VERSION_DEFAULT, http=None):
        import requests
        self.url = f"https://graph.facebook.com/{api_version}/{page_id}/messages"
        self.headers = {"Authorization": f"Bearer {access_token}"}
        self.http = http or requests

    def _post(self, payload):
        try:
            response = self.http.post(self.url, json=payload, headers=self.headers, timeout=15)
        except Exception as exc:
            log.error("Messenger send failed: %s", exc)
            return False
        if response.status_code >= 400:
            log.error("Messenger API error %s: %s", response.status_code, response.text[:500])
            return False
        return True

    def send_text(self, to, body):
        return self._post({"recipient": {"id": to}, "messaging_type": "RESPONSE",
                           "message": {"text": body[:2000]}})

    def send_rendered(self, to, text, list_button=None):
        body, opts = split_options(text)
        if not (2 <= len(opts) <= 13):
            return self.send_text(to, text)
        quick_replies = [{"content_type": "text", "title": _short(label, 20), "payload": num}
                         for num, label in opts]
        payload = {"recipient": {"id": to}, "messaging_type": "RESPONSE",
                   "message": {"text": (body or list_button or "Choose")[:2000],
                               "quick_replies": quick_replies}}
        return self._post(payload) or self.send_text(to, text)


class TelegramClient:
    """Telegram Bot API client. Tokens are held in memory and never logged."""

    def __init__(self, token, http=None):
        import requests
        self.url = f"https://api.telegram.org/bot{token}"
        self.http = http or requests

    def _post(self, method, payload):
        try:
            response = self.http.post(f"{self.url}/{method}", json=payload, timeout=15)
        except Exception as exc:
            # The Bot API token is part of the URL; do not log exception text.
            log.error("Telegram %s request failed (%s)", method, type(exc).__name__)
            return False
        if response.status_code >= 400:
            log.error("Telegram %s API error %s: %s", method, response.status_code,
                      response.text[:500])
            return False
        try:
            result = response.json()
        except (AttributeError, ValueError):
            result = None
        if isinstance(result, dict) and not result.get("ok", False):
            log.error("Telegram %s API rejected request: %s", method,
                      result.get("description", "unknown error"))
            return False
        return True

    def send_text(self, to, body):
        return self._post("sendMessage", {"chat_id": to, "text": body[:4096]})

    def send_rendered(self, to, text, list_button=None):
        body, opts = split_options(text)
        if not opts:
            return self.send_text(to, text)
        keyboard = []
        for start in range(0, len(opts), 2):
            keyboard.append([{"text": _short(label, 64), "callback_data": num}
                             for num, label in opts[start:start + 2]])
        payload = {"chat_id": to, "text": (body or list_button or "Choose")[:4096],
                   "reply_markup": {"inline_keyboard": keyboard}}
        return self._post("sendMessage", payload) or self.send_text(to, text)

    def answer_callback_query(self, callback_id):
        return self._post("answerCallbackQuery", {"callback_query_id": callback_id})
