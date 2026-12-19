"""
One-time setup: fills your Google Sheet with the tabs the bot expects,
using the sample data in settings.json as the starting content.

Before running:
  1. Create a blank Google Sheet.
  2. Share it (Editor) with the service account email found in service_account.json.
  3. Copy config.example.json to config.json and put your sheet id in it.

Run:
    python setup_sheet.py

WARNING: this overwrites the Settings, Services and Texts tabs. It preserves
Service Messages and Bookings.
"""

import json
import os
import sys

import gspread

from storage import BOOKING_COLUMNS, HERE, load_json
from texts_default import DEFAULT_TEXTS


def get_or_create(sp, title, rows=200, cols=10):
    try:
        return sp.worksheet(title)
    except gspread.WorksheetNotFound:
        return sp.add_worksheet(title=title, rows=rows, cols=cols)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    config = load_json(os.path.join(HERE, "config.json"))
    if not config or config.get("storage") != "sheets":
        sys.exit("Create config.json first (copy config.example.json and fill in sheet_id).")
    settings = load_json(os.path.join(HERE, "settings.json"))

    creds = config.get("credentials_file", "service_account.json")
    client = gspread.service_account(filename=os.path.join(HERE, creds))
    sp = client.open_by_key(config["sheet_id"])

    if input(f"This will overwrite Settings/Services/Texts in '{sp.title}'. Type yes to continue: ") != "yes":
        sys.exit("Cancelled.")

    # --- Settings tab ---
    hours = settings["working_hours"]
    settings_rows = [
        ["key", "value", "note"],
        ["business_name", settings["business_name"], "Shown in the welcome message"],
        ["default_language", settings["default_language"], "ar or en"],
        ["owner_language", settings["owner_language"], "Language of alerts sent to the owner"],
        ["owner_phone", settings.get("owner_phone", ""), "Owner's WhatsApp number, e.g. 01012345678 (gets booking alerts)"],
        ["open", hours["open"], "Opening time, 24h, e.g. 10:00"],
        ["close", hours["close"], "Closing time, 24h, e.g. 20:00"],
        ["slot_minutes", settings["slot_minutes"], "Length of each appointment slot"],
        ["days_off", ", ".join(settings["days_off"]), "English day names, comma separated, e.g. friday, saturday"],
        ["booking_days_ahead", settings["booking_days_ahead"], "How many days ahead customers can book"],
        ["min_notice_minutes", settings.get("min_notice_minutes", 60), "No bookings starting sooner than this many minutes from now"],
        ["reminder_hour", settings.get("reminder_hour", 18), "Hour (0-23, Cairo time) when tomorrow's reminders go out"],
        ["address", settings["address"], "Shown under Location and Hours"],
    ]
    ws = get_or_create(sp, "Settings", cols=3)
    ws.clear()
    ws.update(values=settings_rows, range_name="A1", value_input_option="RAW")

    # --- Services tab ---
    service_rows = [["id", "name_ar", "name_en", "price", "duration_min"]]
    service_rows += [[sv["id"], sv["name_ar"], sv["name_en"], sv["price"],
                      sv.get("duration_min", settings["slot_minutes"])] for sv in settings["services"]]
    ws = get_or_create(sp, "Services", cols=5)
    ws.clear()
    ws.update(values=service_rows, range_name="A1", value_input_option="RAW")

    # --- Texts tab ---
    # Defaults first, then anything this business customised in settings.json.
    ar = {**DEFAULT_TEXTS["ar"], **settings["texts"]["ar"]}
    en = {**DEFAULT_TEXTS["en"], **settings["texts"]["en"]}
    text_rows = [["key", "ar", "en"]] + [[k, ar[k], en.get(k, "")] for k in ar]
    ws = get_or_create(sp, "Texts", cols=3)
    ws.clear()
    ws.update(values=text_rows, range_name="A1", value_input_option="RAW")

    # --- Service Messages tab (existing overrides are preserved) ---
    ws = get_or_create(sp, "Service Messages", cols=4)
    if not ws.get_all_values():
        ws.update(values=[["service_id", "key", "ar", "en"]],
                  range_name="A1", value_input_option="RAW")

    # --- Bookings tab (header only, existing bookings are kept) ---
    ws = get_or_create(sp, "Bookings", cols=len(BOOKING_COLUMNS))
    if not ws.get_all_values():
        ws.update(values=[BOOKING_COLUMNS], range_name="A1", value_input_option="RAW")
    # (Older sheets missing the newer booking columns get them added automatically by the bot.)

    print("Done. Open the sheet and check the tabs. Edit them any time; the bot picks up changes within a minute.")


if __name__ == "__main__":
    main()
