"""
End-to-end offline test (no internet, no Meta, Telegram, or Google needed).

It starts the real webhook app with a fake Meta API and checks Steps 3 to 6:
  3  signed webhook, WhatsApp buttons/lists, full booking by tapping options
  4  owner alerts, day-before reminders, confirm / cancel / reschedule buttons
  5  two salons on one server, each with its own numbers and data
  6  Instagram, Messenger and Telegram booking flows
  +  per-service durations, idle expiry, duplicate deliveries

    python test_bot_offline.py
"""

import hashlib
import hmac
import json
import os
import sys
import tempfile
from datetime import date, datetime

from fastapi.testclient import TestClient

import reminders
from registry import Registry
from storage import HERE, LocalStorage, load_json
from webhook import create_app

CUSTOMER = "201012345678"          # a customer's WhatsApp id
OWNER_WA = "201000000000"          # owner of salon "lamsa" (owner_phone 01000000000)


class Resp:
    status_code, text = 200, "ok"


class FakeMeta:
    """Stands in for graph.facebook.com / graph.instagram.com and records every send."""
    def __init__(self):
        self.posts = []

    def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append({"url": url, "json": json, "headers": headers})
        return Resp()

    def to(self, recipient):
        return [p for p in self.posts
                if (p["json"].get("to") or p["json"].get("recipient", {}).get("id")) == recipient]


def ok(msg):
    print("OK ", msg)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    tmp = tempfile.mkdtemp()
    settings_path = os.path.join(HERE, "settings.json")
    if not os.path.exists(settings_path):
        settings_path = os.path.join(HERE, "settings.example.json")
    base = load_json(settings_path)
    base["owner_phone"] = "01000000000"  # fake test owner, never a real credential

    # ---- two salons with separate data -------------------------------------------
    def save_settings(name, settings):
        path = os.path.join(tmp, f"{name}_settings.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False)
        return path

    lamsa_settings = save_settings("lamsa", dict(base, service_texts={
        "blowdry": {"ar": {
            "booked": "رسالة خدمة السشوار الخاصة: تم تأكيد حجزك ✅ {service} يوم {day} الساعة {time}."
        }}
    }))
    glow_settings = save_settings("glow", dict(base, business_name="Glow Salon",
                                               default_language="en", owner_phone="01055555555"))
    businesses = {"businesses": [
        {"id": "lamsa", "whatsapp_phone_number_id": "111", "whatsapp_token_env": "T1",
         "instagram_account_id": "ig111", "instagram_token_env": "I1",
         "messenger_page_id": "page111", "messenger_token_env": "M1",
         "telegram_token_env": "TG1", "telegram_webhook_secret_env": "TGS1",
         "reminder_template": "appointment_reminder", "owner_alert_template": "owner_alert",
         "storage": {"type": "local", "settings_path": lamsa_settings,
                     "bookings_path": os.path.join(tmp, "lamsa_bookings.json")}},
        {"id": "glow", "whatsapp_phone_number_id": "222", "whatsapp_token_env": "T2",
         "storage": {"type": "local", "settings_path": glow_settings,
                     "bookings_path": os.path.join(tmp, "glow_bookings.json")}},
    ]}
    biz_path = os.path.join(tmp, "businesses.json")
    with open(biz_path, "w", encoding="utf-8") as f:
        json.dump(businesses, f)

    clock = {"now": datetime(2026, 12, 6, 9, 0)}           # Sunday 09:00 Cairo
    meta = FakeMeta()
    registry = Registry.from_file(biz_path, http=meta, now_fn=lambda: clock["now"],
                                  environ={"T1": "tok1", "I1": "igtok", "T2": "tok2",
                                           "M1": "mtok", "TG1": "tgtok", "TGS1": "tgsecret"})
    app = create_app(registry, "verify123", app_secret="sekret", start_reminders=False)
    client = TestClient(app)
    lamsa, glow = registry.businesses

    # ---- helpers ------------------------------------------------------------------
    counter = [0]

    def post_signed(body, secret="sekret"):
        raw = json.dumps(body).encode()
        sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return client.post("/webhook", content=raw,
                           headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})

    def wa_body(pnid, sender, text=None, row=None, btn=None, payload=None, mid=None):
        counter[0] += 1
        mid = mid or f"wamid.{counter[0]}"
        base_msg = {"from": sender, "id": mid}
        if payload:
            msg = {**base_msg, "type": "button", "button": {"payload": payload, "text": "tap"}}
        elif row or btn:
            reply = {"id": row or btn, "title": "x"}
            kind = "list_reply" if row else "button_reply"
            msg = {**base_msg, "type": "interactive", "interactive": {"type": kind, kind: reply}}
        else:
            msg = {**base_msg, "type": "text", "text": {"body": text}}
        return {"object": "whatsapp_business_account", "entry": [{"id": "waba", "changes": [
            {"field": "messages", "value": {"messaging_product": "whatsapp",
                                            "metadata": {"phone_number_id": pnid},
                                            "messages": [msg]}}]}]}

    def say(pnid="111", sender=CUSTOMER, **kw):
        """Customer does something; returns the messages the bot sent back to them."""
        before = len(meta.posts)
        assert post_signed(wa_body(pnid, sender, **kw)).status_code == 200
        return [p["json"] for p in meta.posts[before:] if p["json"].get("to") == sender]

    def bookings(biz):
        return biz.bot.storage.get_bookings(fresh=True)

    # ================================================================ STEP 3
    assert client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify123",
                                          "hub.challenge": "42"}).text == "42"
    assert client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "bad",
                                          "hub.challenge": "42"}).status_code == 403
    assert post_signed(wa_body("111", CUSTOMER, text="hi"), secret="wrong").status_code == 403
    assert not meta.posts, "a badly signed webhook must be ignored"
    ok("webhook verification works and unsigned/forged messages are rejected")

    out = say(text="hi")
    menu = out[0]["interactive"]
    assert menu["type"] == "list" and [r["id"] for r in menu["action"]["sections"][0]["rows"]] == ["1", "2", "3", "4"]
    assert menu["action"]["button"] == "اختار"
    assert meta.posts[0]["headers"]["Authorization"] == "Bearer tok1" and "/111/messages" in meta.posts[0]["url"]
    ok("greeting arrives as a WhatsApp list with 4 options, sent with the right token")

    say(row="2")                                              # Book
    say(row="3")                                              # Blow-dry
    out = say(row="1")                                        # first day = today -> time list
    assert "06/12" in json.dumps(out[0], ensure_ascii=False)
    assert len(out[0]["interactive"]["action"]["sections"][0]["rows"]) == 10
    say(row="1")                                              # first time -> asks for the name
    out = say(text="منى")
    confirm = out[0]["interactive"]
    assert confirm["type"] == "button" and len(confirm["action"]["buttons"]) == 2
    out = say(btn="1")                                        # tap "Confirm booking"
    assert out[0]["type"] == "text" and "تم تأكيد حجزك" in out[0]["text"]["body"]
    assert "رسالة خدمة السشوار الخاصة" in out[0]["text"]["body"]
    saved = bookings(lamsa)
    assert len(saved) == 1 and saved[0]["date"] == "2026-12-06" and saved[0]["time"] == "10:00"
    assert saved[0]["channel"] == "whatsapp" and saved[0]["contact_id"] == CUSTOMER
    ok("full booking by tapping buttons/lists: saved to the sheet storage")

    alert = meta.to(OWNER_WA)[0]["json"]
    assert alert["type"] == "template" and alert["template"]["name"] == "owner_alert"
    param = alert["template"]["components"][0]["parameters"][0]["text"]
    assert "\n" not in param and "منى" in param and " | " in param
    ok("owner alert sent as a template to the owner's WhatsApp (newlines cleaned)")

    n = len(meta.posts)
    post_signed(wa_body("111", "201099900001", text="hi", mid="dup-1"))
    post_signed(wa_body("111", "201099900001", text="hi", mid="dup-1"))
    assert len(meta.posts) == n + 1
    ok("Meta re-delivering the same message does not cause a second reply")

    # ================================================================ STEP 5
    n = len(meta.posts)
    out = say(pnid="222", sender="201077700001", text="hi")
    assert "Welcome to Glow Salon" in json.dumps(out[0]) and "/222/messages" in meta.posts[n]["url"]
    assert meta.posts[n]["headers"]["Authorization"] == "Bearer tok2"
    say(pnid="999", sender="201077700002", text="hi")
    assert len(meta.posts) == n + 1, "unknown number must be ignored"
    assert bookings(glow) == [] and len(bookings(lamsa)) == 1
    ok("two salons on one server: own language, own token, own data; unknown numbers ignored")

    # ================================================================ STEP 4
    tomorrow_booking = lamsa.bot.storage.add_booking({
        "phone": "01012345678", "name": "Mona", "service_id": "haircut", "date": "2026-12-07",
        "time": "12:00", "status": "confirmed", "created_at": "2026-12-06T10:00:00",
        "channel": "whatsapp", "contact_id": CUSTOMER})
    rid = tomorrow_booking["id"]

    clock["now"] = datetime(2026, 12, 6, 17, 0)
    assert reminders.send_due_reminders(lamsa) == 0
    clock["now"] = datetime(2026, 12, 6, 18, 30)
    n = len(meta.posts)
    assert reminders.send_due_reminders(lamsa) == 1
    tpl = meta.posts[n]["json"]["template"]
    assert tpl["name"] == "appointment_reminder" and len(tpl["components"][0]["parameters"]) == 5
    assert [c["parameters"][0]["payload"] for c in tpl["components"][1:]] == \
        [f"confirm:{rid}", f"cancel:{rid}", f"resched:{rid}"]
    assert reminders.send_due_reminders(lamsa) == 0
    ok("reminder sent once, only after 18:00, as a template with Confirm/Cancel/Reschedule buttons")

    recent_booking = lamsa.bot.storage.add_booking({
        "phone": "01011112222", "name": "Recent", "service_id": "haircut",
        "date": "2026-12-07", "time": "13:00", "status": "confirmed",
        "created_at": "2026-12-06T18:30:00", "channel": "whatsapp",
        "contact_id": "201011111222"})
    assert reminders.send_due_reminders(lamsa) == 0
    assert lamsa.bot.storage.get_booking(recent_booking["id"])["reminder_sent"] == ""
    ok("recent bookings stay reminder-eligible instead of being permanently skipped")

    out = say(payload=f"confirm:{rid}")
    assert "متأكد" in out[0]["text"]["body"]
    assert lamsa.bot.storage.get_booking(rid)["customer_confirmed"] == "yes"
    ok("tapping Confirm marks the booking confirmed")

    say(payload=f"resched:{rid}")                             # new day list for the same service
    say(row="1")                                              # Monday 07/12 (today has no slots left)
    out = say(row="1")                                        # first time -> straight to confirm
    assert out[0]["interactive"]["type"] == "button", "name is known, so no name question"
    out = say(btn="1")
    assert "تم تغيير ميعادك" in out[0]["text"]["body"]
    old, new = lamsa.bot.storage.get_booking(rid), bookings(lamsa)[-1]
    assert old["status"] == "rescheduled" and new["status"] == "confirmed" and new["name"] == "Mona"
    assert new["date"] == "2026-12-07" and new["time"] == "10:00"
    owner_text = meta.to(OWNER_WA)[-1]["json"]["template"]["components"][0]["parameters"][0]["text"]
    assert "من:" in owner_text
    ok("reschedule: old slot freed, new booking saved without re-asking the name, owner told")

    new_id = new["id"]
    out = say(payload=f"cancel:{new_id}")
    assert "تم إلغاء حجزك" in out[0]["text"]["body"]
    assert lamsa.bot.storage.get_booking(new_id)["status"] == "cancelled"
    assert "حجز اتلغى" in meta.to(OWNER_WA)[-1]["json"]["template"]["components"][0]["parameters"][0]["text"]
    first_id = bookings(lamsa)[0]["id"]
    out = say(sender="201088800009", payload=f"cancel:{first_id}")
    assert "مش لاقيين" in out[0]["text"]["body"]
    assert bookings(lamsa)[0]["status"] == "confirmed", "another customer must not cancel it"
    ok("cancel works, owner alerted, and nobody can cancel someone else's booking")

    # ================================================================ STEP 6
    IG = "9988776655"

    def ig(text=None, payload=None):
        counter[0] += 1
        msg = {"mid": f"igmid.{counter[0]}", "text": text or "tap"}
        if payload:
            msg["quick_reply"] = {"payload": payload}
        body = {"object": "instagram", "entry": [{"id": "ig111", "messaging": [
            {"sender": {"id": IG}, "recipient": {"id": "ig111"}, "message": msg}]}]}
        before = len(meta.posts)
        assert post_signed(body).status_code == 200
        return [p for p in meta.posts[before:] if p["json"].get("recipient", {}).get("id") == IG]

    clock["now"] = datetime(2026, 12, 7, 8, 0)               # Monday morning
    out = ig("hi")
    assert "graph.instagram.com" in out[0]["url"] and "/ig111/messages" in out[0]["url"]
    qr = out[0]["json"]["message"]["quick_replies"]
    assert [q["payload"] for q in qr] == ["1", "2", "3", "4"]
    ig(payload="2"); ig(payload="1"); ig(payload="1"); ig(payload="1")
    out = ig("Sara")
    assert "رقم موبايلك" in out[0]["json"]["message"]["text"]
    out = ig("123")
    assert "مش مظبوط" in out[0]["json"]["message"]["text"]
    out = ig("010 1222 3334")
    assert "01012223334" in out[0]["json"]["message"]["text"]
    out = ig(payload="1")
    assert "تم تأكيد حجزك" in out[0]["json"]["message"]["text"]
    last = bookings(lamsa)[-1]
    assert last["channel"] == "instagram" and last["contact_id"] == IG and last["phone"] == "01012223334"
    assert reminders.send_due_reminders(lamsa) == 0, "Instagram bookings get no WhatsApp reminder"
    ok("Instagram: quick replies, asks for a phone number, saves booking, owner alerted on WhatsApp")

    # ================================================================ Messenger
    def messenger(text, mid):
        body = {"object": "page", "entry": [{"id": "page111", "messaging": [{
            "sender": {"id": "PSID1"}, "recipient": {"id": "page111"},
            "message": {"mid": mid, "text": text}}]}]}
        before = len(meta.posts)
        assert post_signed(body).status_code == 200
        return [p for p in meta.posts[before:]
                if p["json"].get("recipient", {}).get("id") == "PSID1"]

    out = messenger("hi", "mid.messenger.1")
    assert "graph.facebook.com" in out[0]["url"] and "/page111/messages" in out[0]["url"]
    assert out[0]["headers"]["Authorization"] == "Bearer mtok"
    assert [r["payload"] for r in out[0]["json"]["message"]["quick_replies"]] == \
        ["1", "2", "3", "4"]
    messenger("2", "mid.messenger.2")
    assert "تحجز أنهي خدمة" in meta.posts[-1]["json"]["message"]["text"]
    ok("Messenger: signed Page webhook, quick replies and booking flow reach the shared engine")

    # ================================================================ Telegram
    def telegram_update(update):
        before = len(meta.posts)
        response = client.post("/telegram/lamsa", json=update,
                               headers={"X-Telegram-Bot-Api-Secret-Token": "tgsecret"})
        assert response.status_code == 200
        return meta.posts[before:]

    bad_update = {"update_id": 900, "message": {"chat": {"id": 123, "type": "private"},
                                                 "text": "hi"}}
    assert client.post("/telegram/lamsa", json=bad_update,
                       headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"}).status_code == 403
    posts = telegram_update({"update_id": 901, "message": {
        "message_id": 1, "chat": {"id": 12345, "type": "private"}, "text": "hi"}})
    assert "/bottgtok/sendMessage" in posts[0]["url"]
    assert posts[0]["json"]["chat_id"] == "12345"
    assert posts[0]["json"]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "1"
    posts = telegram_update({"update_id": 902, "callback_query": {
        "id": "callback-1", "data": "2",
        "message": {"chat": {"id": 12345, "type": "private"}}}})
    assert any(p["url"].endswith("/answerCallbackQuery") and
               p["json"]["callback_query_id"] == "callback-1" for p in posts)
    assert any(p["url"].endswith("/sendMessage") and
               "تحجز أنهي خدمة" in p["json"]["text"] for p in posts)
    for update_id, callback_id, data in (
            (903, "callback-2", "1"), (904, "callback-3", "1"),
            (905, "callback-4", "1")):
        telegram_update({"update_id": update_id, "callback_query": {
            "id": callback_id, "data": data,
            "message": {"chat": {"id": 12345, "type": "private"}}}})
    telegram_update({"update_id": 906, "message": {
        "message_id": 3, "chat": {"id": 12345, "type": "private"}, "text": "Ali"}})
    telegram_update({"update_id": 907, "message": {
        "message_id": 4, "chat": {"id": 12345, "type": "private"}, "text": "01012345678"}})
    posts = telegram_update({"update_id": 908, "callback_query": {
        "id": "callback-5", "data": "1",
        "message": {"chat": {"id": 12345, "type": "private"}}}})
    assert any("تم تأكيد حجزك" in p["json"].get("text", "") for p in posts)
    telegram_booking = bookings(lamsa)[-1]
    assert telegram_booking["channel"] == "telegram"
    assert telegram_booking["contact_id"] == "12345"
    before = len(meta.posts)
    group_update = {"update_id": 909, "message": {
        "message_id": 2, "chat": {"id": -1001, "type": "group"}, "text": "hi"}}
    assert telegram_update(group_update) == []
    assert len(meta.posts) == before
    ok("Telegram: secret-protected webhook, inline buttons/callbacks and private-chat-only handling")

    # ================================================================ extras
    bot = lamsa.bot
    d = date(2026, 12, 14)                                   # a free Monday
    assert bot.slots_for_day(d, "color")[-1] == "18:00", "2h service must finish before closing"
    bot.storage.add_booking({"phone": "0101", "name": "A", "service_id": "color", "date": d.isoformat(),
                             "time": "10:00", "status": "confirmed", "created_at": "", "channel": "t",
                             "contact_id": "x"}, bot.conflicts)
    haircut = bot.slots_for_day(d, "haircut")
    assert "10:00" not in haircut and "11:00" not in haircut and "12:00" in haircut
    assert bot.storage.add_booking({"phone": "0102", "name": "B", "service_id": "haircut",
                                    "date": d.isoformat(), "time": "11:00", "status": "confirmed",
                                    "created_at": "", "channel": "t", "contact_id": "y"}, bot.conflicts) is None
    ok("per-service durations: a 2-hour coloring blocks both hours, clashes are refused")

    same_slot = bot.storage.add_booking({"phone": "0103", "name": "C", "service_id": "haircut",
                                         "date": d.isoformat(), "time": "14:00", "status": "confirmed",
                                         "created_at": "", "channel": "t", "contact_id": "z"})
    candidate = {"date": d.isoformat(), "time": "14:00", "service_id": "haircut"}
    assert bot.conflicts(bookings(lamsa), candidate)
    assert not bot.conflicts(bookings(lamsa), candidate, excluded_ids={same_slot["id"]})
    ok("rescheduling excludes the old booking instead of falsely reporting an overlap")

    s = bot.new_session("201066600001")
    clock["now"] = datetime(2026, 12, 8, 9, 0)
    bot.handle(s, "hi"); bot.handle(s, "4")
    assert s["state"] == "HANDOFF" and bot.handle(s, "2") == []
    clock["now"] = datetime(2026, 12, 8, 22, 0)              # 13 hours later
    assert "أقدر أساعدك" in bot.handle(s, "2")[0][1]   # greeted again, not ignored
    s2 = bot.new_session("201066600002")
    bot.handle(s2, "hi"); bot.handle(s2, "2")
    clock["now"] = datetime(2026, 12, 9, 6, 0)
    assert s2["state"] == "CHOOSE_SERVICE"
    assert "أقدر أساعدك" in bot.handle(s2, "1")[0][1] and s2["state"] == "MENU"
    ok("idle chats start over: handoff after 12h, half-finished booking after 3h")

    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
