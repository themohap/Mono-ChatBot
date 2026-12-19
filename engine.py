"""
Conversation engine for the Appointment Bot.

The engine knows NOTHING about WhatsApp, Instagram or the terminal. It takes a
customer's text and returns a list of replies; the channel code (channels.py,
router.py) delivers them.

    bot = Bot(storage)
    session = bot.new_session("201012345678", channel="whatsapp")
    replies = bot.handle(session, "hi")      # -> [("customer", "...menu...")]

Each reply is a tuple: (recipient, text), recipient is "customer" or "owner".

All business text and numbers come from the settings (settings.json or the Google
Sheet). Texts a business has not defined fall back to texts_default.py.
"""

import re
from datetime import date, datetime, time, timedelta

from texts_default import DEFAULT_TEXTS

WEEKDAY_KEYS = ["monday", "tuesday", "wednesday", "thursday",
                "friday", "saturday", "sunday"]

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

MENU_WORDS = {"menu", "0", "قائمة", "القائمة"}
ENGLISH_WORDS = {"english", "en"}
ARABIC_WORDS = {"عربي", "عربى", "arabic", "ar"}

FLOW_IDLE_HOURS = 3       # a half-finished chat starts over from the menu after this
HANDOFF_IDLE_HOURS = 12   # after this the bot takes over again following a handoff


# ---------------------------------------------------------------- small helpers

def to_minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def hhmm_from_minutes(total):
    return f"{total // 60:02d}:{total % 60:02d}"


def normalize_phone(raw):
    """'+20 101 234 5678' / '201012345678' / '١٠١٢٣٤٥٦٧٨' -> '01012345678'."""
    digits = re.sub(r"\D", "", str(raw).translate(ARABIC_DIGITS))
    if digits.startswith("0020"):
        digits = digits[2:]
    if digits.startswith("20") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif len(digits) == 10 and digits.startswith("1"):
        digits = "0" + digits
    return digits


def is_valid_phone(phone):
    return 9 <= len(phone) <= 15 and phone.isdigit()


def to_whatsapp_id(phone):
    """'01012345678' -> '201012345678' (the format WhatsApp wants)."""
    digits = normalize_phone(phone)
    return "20" + digits[1:] if digits.startswith("0") else digits


class Bot:
    def __init__(self, storage, now_fn=datetime.now):
        self.storage = storage
        self.now = now_fn  # injectable so tests can fake the clock

    @property
    def s(self):
        """Current business settings (storage caches them, so this is cheap)."""
        return self.storage.get_settings()

    # ------------------------------------------------------------------ texts & labels

    def t(self, lang, key, service_id=None, **kwargs):
        """Resolve service override, business text, then built-in default."""
        settings = self.s
        service_text = settings.get("service_texts", {}).get(str(service_id), {})
        template = service_text.get(lang, {}).get(key)
        template = (template or settings["texts"].get(lang, {}).get(key)
                    or DEFAULT_TEXTS[lang][key])
        return template.format(**kwargs)

    def service(self, service_id):
        return next((sv for sv in self.s["services"] if sv["id"] == service_id), None)

    def day_label(self, d, lang):
        return f"{self.s['weekdays'][lang][d.weekday()]} {d.strftime('%d/%m')}"

    def time_label(self, hhmm, lang):
        h, m = (int(x) for x in hhmm.split(":"))
        suffix = self.t(lang, "am") if h < 12 else self.t(lang, "pm")
        return f"{h % 12 or 12}:{m:02d} {suffix}"

    # ------------------------------------------------------------------ availability
    # The day is cut into slots of `slot_minutes`. A service may need several slots
    # in a row (duration_min). A booking "occupies" all of its slots (cells).

    def cells_for(self, hhmm, service_id, settings):
        """The slot start-times a booking at `hhmm` for this service would occupy."""
        step = settings["slot_minutes"]
        sv = next((x for x in settings["services"] if x["id"] == service_id), None)
        duration = (sv or {}).get("duration_min") or step
        count = max(1, -(-int(duration) // step))   # round up
        start = to_minutes(hhmm)
        return [hhmm_from_minutes(start + i * step) for i in range(count)]

    def occupied(self, bookings, settings):
        busy = set()
        for b in bookings:
            if b["status"] == "confirmed":
                for cell in self.cells_for(b["time"], b["service_id"], settings):
                    busy.add((b["date"], cell))
        return busy

    def conflicts(self, bookings, new, excluded_ids=None):
        """Used by storage at save time: does `new` overlap an existing booking?"""
        settings = self.s
        excluded_ids = {str(booking_id) for booking_id in (excluded_ids or ())}
        other_bookings = [b for b in bookings
                          if str(b.get("id", "")) not in excluded_ids]
        busy = self.occupied(other_bookings, settings)
        return any((new["date"], c) in busy
                   for c in self.cells_for(new["time"], new["service_id"], settings))

    def slots_for_day(self, d, service_id, busy=None):
        """Start times (as 'HH:MM') on date `d` where this service fits."""
        settings = self.s
        if busy is None:
            busy = self.occupied(self.storage.get_bookings(), settings)
        step = settings["slot_minutes"]
        start = to_minutes(settings["working_hours"]["open"])
        end = to_minutes(settings["working_hours"]["close"])
        earliest = self.now() + timedelta(minutes=int(settings.get("min_notice_minutes", 60)))
        slots, cur = [], start
        while cur + step <= end:
            hhmm = hhmm_from_minutes(cur)
            cells = self.cells_for(hhmm, service_id, settings)
            fits_before_closing = to_minutes(cells[-1]) + step <= end
            starts_late_enough = datetime.combine(d, time(cur // 60, cur % 60)) >= earliest
            all_free = all((d.isoformat(), c) not in busy for c in cells)
            if fits_before_closing and starts_late_enough and all_free:
                slots.append(hhmm)
            cur += step
        return slots

    def available_days(self, service_id):
        settings = self.s
        busy = self.occupied(self.storage.get_bookings(), settings)  # read bookings once
        today = self.now().date()
        days = []
        for i in range(settings["booking_days_ahead"] + 1):
            d = today + timedelta(days=i)
            if WEEKDAY_KEYS[d.weekday()] in settings["days_off"]:
                continue
            if self.slots_for_day(d, service_id, busy):
                days.append(d)
        return days

    @staticmethod
    def pick(text, count):
        """'2' -> 2 if it is a valid choice between 1 and `count`, else None."""
        if text.isdigit() and 1 <= int(text) <= count:
            return int(text)
        return None

    # ------------------------------------------------------------------ sessions

    def new_session(self, contact_id, channel="whatsapp"):
        """
        One session per customer per channel. `contact_id` is the WhatsApp number,
        or the Instagram-scoped id. Instagram gives no phone number, so the bot asks.
        """
        phone = normalize_phone(contact_id) if channel in ("whatsapp", "terminal") else None
        return {"contact_id": str(contact_id), "channel": channel, "phone": phone,
                "state": "NEW", "lang": self.s["default_language"], "data": {},
                "last_seen": None}

    def _expire_if_idle(self, session):
        last = session.get("last_seen")
        if last and session["state"] != "NEW":
            limit = HANDOFF_IDLE_HOURS if session["state"] == "HANDOFF" else FLOW_IDLE_HOURS
            if self.now() - last > timedelta(hours=limit):
                session["state"], session["data"] = "NEW", {}

    # ------------------------------------------------------------------ main entry

    def handle(self, session, text):
        """Process one incoming customer message and return the replies to send."""
        self._expire_if_idle(session)
        session["last_seen"] = self.now()
        text = text.strip().translate(ARABIC_DIGITS)
        low = text.lower()

        if session["state"] == "NEW":
            return self.enter(session, "MENU")

        if low in ENGLISH_WORDS:
            session["lang"] = "en"
            return self.enter(session, "MENU")
        if low in ARABIC_WORDS:
            session["lang"] = "ar"
            return self.enter(session, "MENU")
        if low in MENU_WORDS:
            return self.enter(session, "MENU")

        return getattr(self, "on_" + session["state"].lower())(session, text)

    def handle_action(self, session, action, booking_id):
        """
        A tap on a reminder button: action is 'confirm', 'cancel' or 'resched'.
        Works from any session state (the customer may not have chatted for a day).
        """
        session["last_seen"] = self.now()
        lang = session["lang"]
        b = self.storage.get_booking(booking_id)
        # The booking must be live and belong to this customer.
        ok = (b and b["status"] == "confirmed"
              and (not b["contact_id"] or b["contact_id"] == session["contact_id"]))
        if not ok:
            session["state"], session["data"] = "MENU", {}
            return [("customer", self.t(lang, "booking_not_found"))]

        sv = self.service(b["service_id"])
        olang = self.s["owner_language"]
        d = date.fromisoformat(b["date"])

        if action == "confirm":
            self.storage.update_booking(booking_id, customer_confirmed="yes")
            session["state"], session["data"] = "MENU", {}
            return [("customer", self.t(lang, "reminder_confirmed",
                                        service_id=b["service_id"]))]

        if action == "cancel":
            self.storage.update_booking(booking_id, status="cancelled")
            session["state"], session["data"] = "MENU", {}
            owner_msg = self.t(olang, "owner_cancelled", name=b["name"], phone=b["phone"],
                               service=(sv or {}).get("name_" + olang, b["service_id"]),
                               day=self.day_label(d, olang), time=self.time_label(b["time"], olang),
                               service_id=b["service_id"])
            return [("customer", self.t(lang, "cancelled_by_customer",
                                        service_id=b["service_id"])), ("owner", owner_msg)]

        if action == "resched":
            session["phone"] = b["phone"]
            session["data"] = {"service_id": b["service_id"], "reschedule_id": booking_id,
                               "name": b["name"], "old_day": b["date"], "old_time": b["time"]}
            return self.enter(session, "CHOOSE_DAY")

        session["state"], session["data"] = "MENU", {}
        return [("customer", self.t(lang, "booking_not_found"))]

    # ------------------------------------------------------------------ prompts

    def enter(self, session, state):
        """Move to a state and return the message that asks for that state's input."""
        lang = session["lang"]
        session["state"] = state
        C = lambda msg: ("customer", msg)

        if state == "MENU":
            session["data"] = {}
            return [C(self.t(lang, "menu", business=self.s["business_name"]))]

        data = session["data"]

        if state == "CHOOSE_SERVICE":
            lines = [self.t(lang, "service_line", n=i, name=sv["name_" + lang], price=sv["price"])
                     for i, sv in enumerate(self.s["services"], 1)]
            return [C(self.t(lang, "choose_service") + "\n" + "\n".join(lines))]

        if state == "CHOOSE_DAY":
            days = self.available_days(data["service_id"])
            if not days:
                session["state"], session["data"] = "MENU", {}
                return [C(self.t(lang, "no_availability"))]
            data["days"] = [d.isoformat() for d in days]
            lines = [f"{i}. {self.day_label(d, lang)}" for i, d in enumerate(days, 1)]
            return [C(self.t(lang, "choose_day") + "\n" + "\n".join(lines))]

        if state == "CHOOSE_TIME":
            d = date.fromisoformat(data["day"])
            slots = self.slots_for_day(d, data["service_id"])
            if not slots:  # someone grabbed the last slot meanwhile
                return self.enter(session, "CHOOSE_DAY")
            data["slots"] = slots
            lines = [f"{i}. {self.time_label(h, lang)}" for i, h in enumerate(slots, 1)]
            header = self.t(lang, "choose_time", day=self.day_label(d, lang))
            return [C(header + "\n" + "\n".join(lines))]

        if state == "ASK_NAME":
            return [C(self.t(lang, "ask_name"))]

        if state == "ASK_PHONE":
            return [C(self.t(lang, "ask_phone"))]

        if state == "CONFIRM":
            sv = self.service(data["service_id"])
            d = date.fromisoformat(data["day"])
            return [C(self.t(lang, "confirm",
                             service_id=data["service_id"],
                             service=sv["name_" + lang], price=sv["price"],
                             day=self.day_label(d, lang),
                             time=self.time_label(data["time"], lang),
                             name=data["name"], phone=session["phone"]))]

        raise ValueError(f"Unknown state: {state}")

    # ------------------------------------------------------------------ state handlers

    def _invalid_then(self, session, state):
        return [("customer", self.t(session["lang"], "invalid"))] + self.enter(session, state)

    def on_menu(self, session, text):
        lang = session["lang"]
        choice = self.pick(text, 4)

        if choice == 1:  # services and prices (bullets, not numbers: it is information)
            lines = [self.t(lang, "service_info_line", name=sv["name_" + lang], price=sv["price"])
                     for sv in self.s["services"]]
            header = self.t(lang, "services_header") + "\n" + "\n".join(lines)
            return [("customer", header)] + self.enter(session, "MENU")

        if choice == 2:
            return self.enter(session, "CHOOSE_SERVICE")

        if choice == 3:  # location and hours
            hours = self.s["working_hours"]
            off = ", ".join(self.s["weekdays"][lang][WEEKDAY_KEYS.index(k)]
                            for k in self.s["days_off"])
            msg = self.t(lang, "location", address=self.s["address"],
                         open=self.time_label(hours["open"], lang),
                         close=self.time_label(hours["close"], lang), days_off=off)
            return [("customer", msg)] + self.enter(session, "MENU")

        if choice == 4:  # human handoff: bot goes quiet until the customer types "menu"
            session["state"] = "HANDOFF"
            who = session["phone"] or f"Instagram ({session['contact_id']})"
            owner_msg = self.t(self.s["owner_language"], "owner_handoff", phone=who)
            return [("customer", self.t(lang, "handoff")), ("owner", owner_msg)]

        return self.enter(session, "MENU")  # anything else: show the menu again

    def on_choose_service(self, session, text):
        choice = self.pick(text, len(self.s["services"]))
        if choice is None:
            return self._invalid_then(session, "CHOOSE_SERVICE")
        session["data"]["service_id"] = self.s["services"][choice - 1]["id"]
        return self.enter(session, "CHOOSE_DAY")

    def on_choose_day(self, session, text):
        days = session["data"]["days"]
        choice = self.pick(text, len(days))
        if choice is None:
            return self._invalid_then(session, "CHOOSE_DAY")
        session["data"]["day"] = days[choice - 1]
        return self.enter(session, "CHOOSE_TIME")

    def on_choose_time(self, session, text):
        slots = session["data"]["slots"]
        choice = self.pick(text, len(slots))
        if choice is None:
            return self._invalid_then(session, "CHOOSE_TIME")
        session["data"]["time"] = slots[choice - 1]
        if session["data"].get("name"):          # rescheduling: we already know the name
            return self.enter(session, "CONFIRM")
        return self.enter(session, "ASK_NAME")

    def on_ask_name(self, session, text):
        if not text or len(text) > 40:
            return self._invalid_then(session, "ASK_NAME")
        session["data"]["name"] = text
        if not session["phone"]:                 # Instagram: no phone number yet
            return self.enter(session, "ASK_PHONE")
        return self.enter(session, "CONFIRM")

    def on_ask_phone(self, session, text):
        phone = normalize_phone(text)
        if not is_valid_phone(phone):
            return [("customer", self.t(session["lang"], "invalid_phone"))] + self.enter(session, "ASK_PHONE")
        session["phone"] = phone
        return self.enter(session, "CONFIRM")

    def on_confirm(self, session, text):
        lang = session["lang"]
        data = session["data"]
        choice = self.pick(text, 2)

        if choice == 2:  # customer cancels while confirming
            session["state"], session["data"] = "MENU", {}
            return [("customer", self.t(lang, "cancelled",
                                        service_id=data["service_id"]))]
        if choice != 1:
            return self._invalid_then(session, "CONFIRM")

        # Storage re-checks for clashes at the moment of saving, so two customers can
        # never end up with overlapping times. It returns None if we lost the race.
        reschedule_id = data.get("reschedule_id")
        if reschedule_id:
            def conflict_fn(bookings, new):
                return self.conflicts(bookings, new, excluded_ids={reschedule_id})
        else:
            conflict_fn = self.conflicts
        saved = self.storage.add_booking({
            "phone": session["phone"], "name": data["name"],
            "service_id": data["service_id"], "date": data["day"], "time": data["time"],
            "status": "confirmed", "created_at": self.now().isoformat(timespec="seconds"),
            "channel": session["channel"], "contact_id": session["contact_id"],
        }, conflict_fn)
        if saved is None:
            data.pop("time", None)
            return [("customer", self.t(lang, "slot_taken"))] + self.enter(session, "CHOOSE_TIME")

        sv = self.service(data["service_id"])
        d = date.fromisoformat(data["day"])
        olang = self.s["owner_language"]
        names = dict(name=data["name"], phone=session["phone"])

        if data.get("reschedule_id"):
            self.storage.update_booking(data["reschedule_id"], status="rescheduled")
            old_d = date.fromisoformat(data["old_day"])
            customer_msg = self.t(lang, "rescheduled", service_id=data["service_id"],
                                  service=sv["name_" + lang],
                                  day=self.day_label(d, lang),
                                  time=self.time_label(data["time"], lang))
            owner_msg = self.t(olang, "owner_rescheduled", service_id=data["service_id"],
                               service=sv["name_" + olang],
                               old_day=self.day_label(old_d, olang),
                               old_time=self.time_label(data["old_time"], olang),
                               day=self.day_label(d, olang),
                               time=self.time_label(data["time"], olang), **names)
        else:
            customer_msg = self.t(lang, "booked", service_id=data["service_id"],
                                  service=sv["name_" + lang],
                                  day=self.day_label(d, lang),
                                  time=self.time_label(data["time"], lang))
            owner_msg = self.t(olang, "owner_new_booking", service_id=data["service_id"],
                               service=sv["name_" + olang],
                               day=self.day_label(d, olang),
                               time=self.time_label(data["time"], olang), **names)

        session["state"], session["data"] = "MENU", {}
        return [("customer", customer_msg), ("owner", owner_msg)]

    def on_handoff(self, session, text):
        # The owner talks to the customer directly; the bot stays silent.
        # (Typing "menu" is handled in handle() and brings the bot back.)
        return []
