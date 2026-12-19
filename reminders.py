"""
Day-before reminders (Step 4).

Every few minutes the server checks each business: after the business's
"reminder_hour" (default 18:00 Cairo time) every confirmed WhatsApp booking for
TOMORROW that has not had a reminder yet gets one.

A reminder goes out more than 24 hours after the customer's last message, so
WhatsApp requires an approved TEMPLATE with three quick-reply buttons
(Confirm / Cancel / Reschedule). Template body, in this variable order:

    {{1}} customer name   {{2}} service   {{3}} day   {{4}} time   {{5}} business name

Example Arabic body:
    أهلاً {{1}} 👋 تذكير بموعدك: {{2}} يوم {{3}} الساعة {{4}} في {{5}}. تحب تأكد ولا تغير الميعاد؟

Each sent reminder is marked in the Bookings sheet (column reminder_sent), so a
reminder is never sent twice, even if the server restarts.
Instagram customers get no reminders: Instagram only allows replies within 24 hours.
"""

import logging
import threading
from collections import Counter
from datetime import date, datetime, timedelta

from engine import to_whatsapp_id

log = logging.getLogger("appointment_bot.reminders")

MAX_ATTEMPTS = 3
_failures = Counter()   # (business id, booking id) -> failed attempts


def send_due_reminders(biz):
    """Send all reminders that are due for one business. Returns how many were sent."""
    bot = biz.bot
    settings = bot.s
    template = biz.cfg.get("reminder_template")
    if not template or biz.wa is None:
        return 0
    now = bot.now()
    if now.hour < int(settings.get("reminder_hour", 18)):
        return 0

    tpl_lang = biz.cfg.get("reminder_template_lang", "ar")
    label_lang = tpl_lang[:2] if tpl_lang[:2] in ("ar", "en") else "ar"
    tomorrow = (now.date() + timedelta(days=1)).isoformat()
    sent = 0

    for b in bot.storage.get_bookings(fresh=True):
        if (b["date"] != tomorrow or b["status"] != "confirmed"
                or b["reminder_sent"] or b["channel"] not in ("whatsapp", "")):
            continue
        # A customer who booked in the last 3 hours does not need a reminder yet.
        try:
            created = datetime.fromisoformat(b["created_at"])
            if now - created < timedelta(hours=3):
                # Leave reminder_sent empty so this booking remains eligible in
                # later reminder runs, after the 3-hour window passes.
                continue
        except ValueError:
            pass

        sv = bot.service(b["service_id"])
        params = [b["name"], (sv or {}).get("name_" + label_lang, b["service_id"]),
                  bot.day_label(date.fromisoformat(b["date"]), label_lang),
                  bot.time_label(b["time"], label_lang), settings["business_name"]]
        to = b["contact_id"] or to_whatsapp_id(b["phone"])
        payloads = [f"confirm:{b['id']}", f"cancel:{b['id']}", f"resched:{b['id']}"]

        if biz.wa.send_template(to, template, tpl_lang, params, payloads):
            bot.storage.update_booking(b["id"], reminder_sent="yes")
            sent += 1
        else:
            key = (biz.id, b["id"])
            _failures[key] += 1
            if _failures[key] >= MAX_ATTEMPTS:
                bot.storage.update_booking(b["id"], reminder_sent="failed")
                log.error("Giving up on reminder for booking %s of %s", b["id"], biz.id)
    return sent


def run_forever(registry, router=None, interval=600, stop_event=None):
    """Background loop: check for due reminders every `interval` seconds."""
    stop_event = stop_event or threading.Event()
    while not stop_event.is_set():
        for biz in registry.businesses:
            try:
                send_due_reminders(biz)
            except Exception:
                log.exception("Reminder run failed for %s", biz.id)
        if router is not None:
            router.prune_sessions()
        stop_event.wait(interval)


def start_background(registry, router=None, interval=600):
    stop = threading.Event()
    threading.Thread(target=run_forever, args=(registry, router, interval, stop),
                     daemon=True, name="reminders").start()
    return stop
