"""
Storage layer for the Appointment Bot.

The engine only talks to a "storage" object with these methods:

    get_settings()                       -> dict  (same shape as settings.json)
    get_bookings(fresh=False)            -> list of booking dicts
    get_booking(booking_id)              -> one booking dict or None (always fresh)
    add_booking(booking, conflict_fn)    -> saved booking, or None if it clashes
    update_booking(booking_id, **fields) -> True/False (change status, reminder_sent, ...)

Two implementations:
    LocalStorage   - settings.json + bookings.json (testing, no internet)
    SheetsStorage  - a Google Sheet (what real clients use)

Google Sheet layout (one spreadsheet per business). Run setup_sheet.py to create it:
    Settings : key | value | note
    Services : id | name_ar | name_en | price | duration_min
    Texts    : key | ar | en
    Bookings : id | date | time | phone | name | service_id | status | created_at |
               channel | contact_id | reminder_sent | customer_confirmed
"""

import json
import logging
import os
import re
import threading
import time

log = logging.getLogger("appointment_bot.storage")
HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULT_WEEKDAYS = {
    "ar": ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"],
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
}

BOOKING_COLUMNS = ["id", "date", "time", "phone", "name", "service_id", "status",
                   "created_at", "channel", "contact_id", "reminder_sent", "customer_confirmed"]


# ---------------------------------------------------------------- helpers

def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def norm_time(value):
    """'9:00', '09:00:00', '9:00 AM', '2:00 PM' -> 'HH:MM' (24h)."""
    v = str(value).strip()
    m = re.match(r"^(\d{1,2}):(\d{2})", v)
    if not m:
        raise ValueError(f"Bad time value: {value!r}")
    h, mins = int(m.group(1)), m.group(2)
    if re.search(r"pm", v, re.I) and h < 12:
        h += 12
    if re.search(r"am", v, re.I) and h == 12:
        h = 0
    return f"{h:02d}:{mins}"


def _number(text):
    text = str(text).strip().replace(",", "")
    return float(text) if "." in text else int(text)


def _int(text, default):
    try:
        return int(str(text).strip())
    except ValueError:
        return default


def slot_is_taken(bookings, date_iso, hhmm):
    """Simple default clash rule: same date and time, confirmed booking."""
    return any(b["date"] == date_iso and b["time"] == hhmm and b["status"] == "confirmed"
               for b in bookings)


def _a1(row, col):
    """(2, 3) -> 'C2'"""
    letters = ""
    while col:
        col, rem = divmod(col - 1, 26)
        letters = chr(65 + rem) + letters
    return f"{letters}{row}"


def _full_booking(rec):
    """Make sure every booking dict has every column."""
    out = {c: "" for c in BOOKING_COLUMNS}
    out.update(rec)
    out["status"] = str(out["status"] or "confirmed").lower()
    return out


# ---------------------------------------------------------------- local files

class LocalStorage:
    """settings.json + bookings.json. Good for testing without internet."""

    def __init__(self, settings_path=None, bookings_path=None):
        self.settings_path = settings_path or os.path.join(HERE, "settings.json")
        self.bookings_path = bookings_path or os.path.join(HERE, "bookings.json")
        self._lock = threading.Lock()

    def get_settings(self):
        return load_json(self.settings_path)

    def get_bookings(self, fresh=False):
        return [_full_booking(b) for b in load_json(self.bookings_path, default=[])]

    def get_booking(self, booking_id):
        return next((b for b in self.get_bookings() if str(b["id"]) == str(booking_id)), None)

    def _write(self, bookings):
        with open(self.bookings_path, "w", encoding="utf-8") as f:
            json.dump(bookings, f, ensure_ascii=False, indent=2)

    def add_booking(self, booking, conflict_fn=None):
        with self._lock:
            bookings = self.get_bookings()
            clash = (conflict_fn(bookings, booking) if conflict_fn
                     else slot_is_taken(bookings, booking["date"], booking["time"]))
            if clash:
                return None
            ids = [int(b["id"]) for b in bookings if str(b["id"]).isdigit()]
            booking = _full_booking({**booking, "id": max(ids, default=0) + 1})
            bookings.append(booking)
            self._write(bookings)
            return booking

    def update_booking(self, booking_id, **fields):
        with self._lock:
            bookings = self.get_bookings()
            for b in bookings:
                if str(b["id"]) == str(booking_id):
                    b.update(fields)
                    self._write(bookings)
                    return True
            return False


# ---------------------------------------------------------------- Google Sheets

class SheetsStorage:
    """
    Reads settings and saves bookings in a Google Sheet.

    - Settings are cached (default 60 s) to stay under Google's read limits.
    - Bookings are cached a few seconds; saving always re-reads the sheet first.
    - If Google is unreachable, the last good copy is used instead of crashing.
    """

    def __init__(self, sheet_id=None, credentials_file="service_account.json",
                 settings_cache_seconds=60, bookings_cache_seconds=10, spreadsheet=None):
        if spreadsheet is None:
            import gspread  # imported here so local testing does not need it
            client = gspread.service_account(filename=credentials_file)
            spreadsheet = client.open_by_key(sheet_id)
        self.sp = spreadsheet
        self.settings_ttl = settings_cache_seconds
        self.bookings_ttl = bookings_cache_seconds
        self._cache = {}
        self._lock = threading.Lock()  # one booking write at a time (per server process)

    def _cached(self, name, ttl, loader):
        entry = self._cache.get(name)
        if entry and time.time() - entry[0] < ttl:
            return entry[1]
        try:
            value = loader()
        except Exception as exc:
            if entry:
                log.warning("Google Sheets read failed (%s); using last good %s", exc, name)
                return entry[1]
            raise
        self._cache[name] = (time.time(), value)
        return value

    # -- settings ------------------------------------------------------------

    def get_settings(self):
        return self._cached("settings", self.settings_ttl, self._read_settings)

    def _rows(self, tab):
        return self.sp.worksheet(tab).get_all_values()  # plain text: keeps '0101...' intact

    def _optional_rows(self, tab):
        import gspread
        try:
            return self._rows(tab)
        except gspread.WorksheetNotFound:
            return []

    def _read_settings(self):
        kv = {}
        for row in self._rows("Settings")[1:]:
            if len(row) >= 2 and row[0].strip():
                kv[row[0].strip()] = row[1].strip()

        services = []
        for row in self._rows("Services")[1:]:
            row = row + [""] * (5 - len(row))
            if row[0].strip():
                svc = {"id": row[0].strip(), "name_ar": row[1].strip(),
                       "name_en": row[2].strip(), "price": _number(row[3])}
                if row[4].strip():
                    svc["duration_min"] = _int(row[4], 0) or None
                services.append(svc)

        texts = {"ar": {}, "en": {}}
        for row in self._rows("Texts")[1:]:
            row = row + [""] * (3 - len(row))
            if row[0].strip():
                texts["ar"][row[0].strip()] = row[1].replace("\\n", "\n")
                texts["en"][row[0].strip()] = row[2].replace("\\n", "\n")

        service_texts = {}
        for row in self._optional_rows("Service Messages")[1:]:
            row = row + [""] * (4 - len(row))
            service_id, key = row[0].strip(), row[1].strip()
            if service_id and key:
                localized = service_texts.setdefault(service_id, {"ar": {}, "en": {}})
                localized["ar"][key] = row[2].replace("\\n", "\n")
                localized["en"][key] = row[3].replace("\\n", "\n")

        return {
            "business_name": kv["business_name"],
            "default_language": kv.get("default_language", "ar"),
            "owner_language": kv.get("owner_language", "ar"),
            "owner_phone": kv.get("owner_phone", ""),
            "working_hours": {"open": norm_time(kv["open"]), "close": norm_time(kv["close"])},
            "slot_minutes": _int(kv.get("slot_minutes", 60), 60),
            "min_notice_minutes": _int(kv.get("min_notice_minutes", 60), 60),
            "reminder_hour": _int(kv.get("reminder_hour", 18), 18),
            "days_off": [d.strip().lower() for d in kv.get("days_off", "").split(",") if d.strip()],
            "booking_days_ahead": _int(kv.get("booking_days_ahead", 7), 7),
            "address": kv.get("address", ""),
            "services": services,
            "weekdays": DEFAULT_WEEKDAYS,
            "texts": texts,
            "service_texts": service_texts,
        }

    # -- bookings ------------------------------------------------------------

    def _ensure_header(self, ws, rows):
        """Add any missing booking columns to the header row (older sheets) and return it."""
        header = [h.strip() for h in rows[0]] if rows else []
        if not header:
            header = list(BOOKING_COLUMNS)
            ws.update(values=[header], range_name="A1", value_input_option="RAW")
            return header
        for col in BOOKING_COLUMNS:
            if col not in header:
                header.append(col)
                ws.update(values=[[col]], range_name=_a1(1, len(header)), value_input_option="RAW")
        return header

    def _parse_bookings(self, rows):
        if not rows:
            return []
        header = [h.strip() for h in rows[0]]
        bookings = []
        for row in rows[1:]:
            rec = _full_booking({header[i]: (row[i].strip() if i < len(row) else "")
                                 for i in range(len(header)) if header[i]})
            if not rec["date"]:
                continue
            try:
                rec["time"] = norm_time(rec["time"])
            except ValueError:
                log.warning("Skipping booking row with bad time: %s", rec)
                continue
            bookings.append(rec)
        return bookings

    def _read_bookings(self):
        return self._parse_bookings(self._rows("Bookings"))

    def get_bookings(self, fresh=False):
        return self._cached("bookings", 0 if fresh else self.bookings_ttl, self._read_bookings)

    def get_booking(self, booking_id):
        return next((b for b in self._read_bookings() if str(b["id"]) == str(booking_id)), None)

    def add_booking(self, booking, conflict_fn=None):
        with self._lock:
            ws = self.sp.worksheet("Bookings")
            rows = ws.get_all_values()          # always fresh, never from cache
            header = self._ensure_header(ws, rows)
            current = self._parse_bookings(rows)
            clash = (conflict_fn(current, booking) if conflict_fn
                     else slot_is_taken(current, booking["date"], booking["time"]))
            if clash:
                return None
            ids = [int(b["id"]) for b in current if str(b["id"]).isdigit()]
            booking = _full_booking({**booking, "id": max(ids, default=0) + 1})
            # RAW keeps '2026-12-06', '10:00' and phone numbers as plain text
            # (otherwise Sheets turns them into dates/numbers and drops the leading 0).
            ws.append_row([booking.get(h, "") for h in header], value_input_option="RAW")
            self._cache.pop("bookings", None)
            return booking

    def update_booking(self, booking_id, **fields):
        with self._lock:
            ws = self.sp.worksheet("Bookings")
            rows = ws.get_all_values()
            header = self._ensure_header(ws, rows)
            for i, row in enumerate(rows[1:], start=2):
                if row and row[0].strip() == str(booking_id):
                    for name, value in fields.items():
                        if name not in header:
                            header.append(name)
                            ws.update(values=[[name]], range_name=_a1(1, len(header)),
                                      value_input_option="RAW")
                        ws.update(values=[[str(value)]], range_name=_a1(i, header.index(name) + 1),
                                  value_input_option="RAW")
                    self._cache.pop("bookings", None)
                    return True
            return False


# ---------------------------------------------------------------- factory

def build_storage(cfg):
    """
    cfg examples:
        {"type": "local"}                                   (or {"storage": "local"})
        {"type": "local", "settings_path": "...", "bookings_path": "..."}
        {"type": "sheets", "sheet_id": "...", "credentials_file": "service_account.json"}
    """
    kind = cfg.get("type") or cfg.get("storage") or "local"
    if kind == "sheets":
        creds = cfg.get("credentials_file", "service_account.json")
        if not os.path.isabs(creds):
            creds = os.path.join(HERE, creds)
        return SheetsStorage(sheet_id=cfg["sheet_id"], credentials_file=creds)
    return LocalStorage(cfg.get("settings_path"), cfg.get("bookings_path"))


def make_storage(config=None):
    """Storage chosen in config.json (used by terminal.py). No config.json = local files."""
    config = config or load_json(os.path.join(HERE, "config.json"), default={}) or {}
    return build_storage(config)
