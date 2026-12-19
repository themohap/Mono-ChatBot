"""
Offline test: runs the real SheetsStorage code against a fake spreadsheet,
so no Google account or internet is needed.

    python test_sheets_offline.py
"""

import os
import re
import sys
from datetime import datetime

from engine import Bot
from storage import HERE, SheetsStorage, load_json


class FakeWorksheet:
    """Mimics the few gspread worksheet methods the bot uses. Cells are plain text."""
    def __init__(self, rows):
        self.rows = rows

    def get_all_values(self):
        return [list(r) for r in self.rows]

    def append_row(self, values, value_input_option=None):
        assert value_input_option == "RAW", "bookings must be written as RAW text"
        self.rows.append([str(v) for v in values])

    def update(self, values, range_name, value_input_option=None):
        assert value_input_option == "RAW"
        m = re.match(r"^([A-Z]+)(\d+)$", range_name)
        col = 0
        for ch in m.group(1):
            col = col * 26 + ord(ch) - 64
        row = int(m.group(2))
        while len(self.rows) < row:
            self.rows.append([])
        r = self.rows[row - 1]
        r.extend([""] * (col - len(r)))
        r[col - 1] = str(values[0][0])


class FakeSpreadsheet:
    def __init__(self, tabs):
        self.tabs = {name: FakeWorksheet(rows) for name, rows in tabs.items()}

    def worksheet(self, name):
        return self.tabs[name]


def build_fake_sheet(settings):
    h = settings["working_hours"]
    return FakeSpreadsheet({
        "Settings": [["key", "value", "note"],
                     ["business_name", settings["business_name"], ""],
                     ["default_language", "ar", ""], ["owner_language", "ar", ""],
                     ["open", h["open"], ""], ["close", h["close"], ""],
                     ["slot_minutes", "60", ""], ["days_off", "friday", ""],
                     ["booking_days_ahead", "7", ""], ["address", settings["address"], ""]],
        "Services": [["id", "name_ar", "name_en", "price", "duration_min"]] +
                    [[s["id"], s["name_ar"], s["name_en"], str(s["price"]), str(s["duration_min"])]
                     for s in settings["services"]],
        "Texts": [["key", "ar", "en"]] +
                 [[k, v.replace("\n", "\\n"), settings["texts"]["en"][k].replace("\n", "\\n")]
                  for k, v in settings["texts"]["ar"].items()],
        "Service Messages": [["service_id", "key", "ar", "en"],
                             ["haircut", "booked",
                              "حجز خاص: {service} يوم {day} الساعة {time}",
                              "Special booking: {service} on {day} at {time}"]],
        # The owner typed this row by hand in the sheet, in 12-hour format:
        # An OLD sheet with only the first 8 columns; the bot must add the new ones itself.
        "Bookings": [["id", "date", "time", "phone", "name", "service_id", "status", "created_at"],
                     ["1", "2026-12-07", "2:00 PM", "01099999999", "Manual", "haircut", "confirmed", ""]],
    })


def chat(bot, session, messages):
    out = []
    for m in messages:
        out = bot.handle(session, m)
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    settings_path = os.path.join(HERE, "settings.json")
    if not os.path.exists(settings_path):
        settings_path = os.path.join(HERE, "settings.example.json")
    settings = load_json(settings_path)
    sheet = build_fake_sheet(settings)
    storage = SheetsStorage(spreadsheet=sheet)
    # Fixed clock: Sunday 6 Dec 2026, 09:00 Cairo time.
    bot = Bot(storage, now_fn=lambda: datetime(2026, 12, 6, 9, 0))

    # 1. Settings are read correctly from the sheet tabs.
    s = bot.s
    assert s["business_name"] == settings["business_name"]
    assert s["days_off"] == ["friday"] and s["slot_minutes"] == 60
    assert len(s["services"]) == 4 and s["services"][0]["price"] == 150
    assert s["services"][1]["duration_min"] == 120
    assert "\n" in s["texts"]["ar"]["menu"], "\\n in a cell must become a real line break"
    assert bot.t("ar", "booked", service_id="haircut", service="قص شعر",
                 day="الاثنين 07/12", time="10:00") == \
        "حجز خاص: قص شعر يوم الاثنين 07/12 الساعة 10:00"
    assert bot.t("ar", "booked", service_id="color", service="صبغة شعر",
                 day="الاثنين 07/12", time="10:00") == \
        settings["texts"]["ar"]["booked"].format(
            service="صبغة شعر", day="الاثنين 07/12", time="10:00")
    print("OK  settings read from sheet")

    # 2. A hand-typed '2:00 PM' booking blocks the 14:00 slot on Monday.
    from datetime import date
    slots = bot.slots_for_day(date(2026, 12, 7), "haircut")
    assert "14:00" not in slots and "13:00" in slots
    print("OK  manual 12-hour booking in the sheet blocks that slot")

    # 3. Two customers race for the same slot (Tuesday 08/12, 11:00).
    #    Both walk through the flow and reach the confirmation step.
    a, b = bot.new_session("01011111111"), bot.new_session("01022222222")
    flow = ["hi", "2", "1", "3"]            # menu -> book -> haircut -> Tuesday
    chat(bot, a, flow); chat(bot, b, flow)
    slot_choice = str(bot.slots_for_day(date(2026, 12, 8), "haircut").index("11:00") + 1)
    for sess, name in ((a, "Mona"), (b, "Sara")):
        chat(bot, sess, [slot_choice, name])
    replies_a = chat(bot, a, ["1"])         # A confirms first
    replies_b = chat(bot, b, ["1"])         # B confirms the same slot afterwards
    assert any(to == "owner" for to, _ in replies_a), "A should be booked and owner alerted"
    assert not any(to == "owner" for to, _ in replies_b), "B must NOT be booked"
    assert "اتحجز لتوه" in replies_b[0][1], "B is told the slot was just taken"
    print("OK  double-booking race: first confirm wins, second is sent back to pick another time")

    # 4. The saved booking is stored as plain text, phone keeps its leading zero.
    rows = sheet.tabs["Bookings"].rows
    header, last = rows[0], rows[-1]
    rec = dict(zip(header, last))
    assert (rec["date"], rec["time"], rec["phone"]) == ("2026-12-08", "11:00", "01011111111"), rec
    assert rec["channel"] == "whatsapp" and "contact_id" in header, "old sheet got the new columns"
    print("OK  booking saved as text (leading 0 kept); old sheet upgraded with new columns")

    # 5. Owner marks the booking 'cancelled' in the sheet -> slot becomes free again.
    last[header.index("status")] = "cancelled"
    storage._cache.pop("bookings", None)
    assert "11:00" in bot.slots_for_day(date(2026, 12, 8), "haircut")
    print("OK  setting status to 'cancelled' in the sheet frees the slot")

    # 5b. The bot can change a booking row (used by reminders and cancel/reschedule buttons).
    assert storage.update_booking(9999, status="x") is False
    new_id = rec["id"]
    assert storage.update_booking(new_id, reminder_sent="yes", status="confirmed")
    assert storage.get_booking(new_id)["reminder_sent"] == "yes"
    print("OK  update_booking changes cells in the sheet")

    # 6. If Google goes down, the bot keeps working from the last good copy.
    storage.settings_ttl = 0
    original = storage._read_settings
    storage._read_settings = lambda: (_ for _ in ()).throw(ConnectionError("offline"))
    assert bot.s["business_name"] == settings["business_name"]
    storage._read_settings = original
    print("OK  Google outage: bot falls back to last good settings")

    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
