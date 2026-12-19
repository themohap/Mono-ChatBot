# Deploying the Appointment Bot (Step 7)

Do these in order. Items marked (slow) involve Meta approval, so start them first.

## 1. Meta setup (slow)
1. developers.facebook.com > create an app (type: Business) and add the **WhatsApp** product.
2. Start **business verification** in Meta Business Settings (needed to message real customers).
3. Add the salon's WhatsApp number (it can no longer be used in the normal WhatsApp app
   unless you use Meta's coexistence option; check current Meta docs).
4. Create a **system user** and generate a **permanent access token** with
   `whatsapp_business_messaging` and `whatsapp_business_management`.
5. Write down: the **Phone number ID** and the **App secret** (Settings > Basic).

## 2. Message templates (slow, needed for reminders and owner alerts)
Create these in WhatsApp Manager > Message templates, category **Utility**, language Arabic:

**appointment_reminder** (5 variables + 3 quick-reply buttons: تأكيد / إلغاء / تغيير الميعاد)
    أهلاً {{1}} 👋 تذكير بموعدك: {{2}} يوم {{3}} الساعة {{4}} في {{5}}. تحب تأكد ولا تغير الميعاد؟

**owner_alert** (1 variable)
    {{1}}

The bot fills the buttons itself (confirm / cancel / reschedule). Do not add URL buttons.

## 3. Google Sheet
Follow the Sheets steps (service account, share the Sheet, `python setup_sheet.py`).
Put the owner's WhatsApp number in the Settings tab (`owner_phone`).

Each business has its own `Texts` tab for shared Arabic/English messages, plus a
`Service Messages` tab for per-service overrides. Use columns
`service_id | key | ar | en`; `service_id` must match the Services tab. Supported
keys include `confirm`, `booked`, `cancelled`, `cancelled_by_customer`,
`rescheduled`, `reminder_confirmed`, `owner_new_booking`, `owner_rescheduled`, and
`owner_cancelled`. Placeholders such as `{name}`, `{service}`, `{price}`, `{day}`,
`{time}`, and `{phone}` are filled by the bot. Resolution order is service override,
business `Texts`, then built-in default; leave an override cell blank to inherit.
For an existing Sheet, add the tab and header row manually; `setup_sheet.py` overwrites
the Settings, Services, and Texts tabs when run.

WhatsApp reminder messages sent outside the 24-hour window must use an approved
Meta template. The current reminder body/template is configured per business, not
overridden per service.

## 4. Host the server
Any host that runs Python/Docker with HTTPS works (Render, Railway, Fly.io, or a small VPS).
- Run: `uvicorn webhook:app_from_env --factory --host 0.0.0.0 --port 8000 --workers 1`
  (or build the included Dockerfile). Keep **one worker**.
- Set the variables from `.env.example` as secrets.
- Copy `businesses.example.json` to `businesses.json` and fill it in (one entry per salon).
- Upload `service_account.json` as a secret file next to the code.
- The Docker build intentionally excludes `businesses.json` and credential files; mount
  them read-only at runtime (for example under `/app/businesses.json` and
  `/app/service_account.json`), or set the corresponding paths to mounted secret files.
- Check `https://YOUR-DOMAIN/health` shows your businesses.
- Set the server timezone to Africa/Cairo (TZ variable).

## 5. Connect Meta to your server
WhatsApp > Configuration > Webhook:
- Callback URL: `https://YOUR-DOMAIN/webhook`
- Verify token: the same text as VERIFY_TOKEN
- Subscribe to the **messages** field.

## 6. Instagram (optional, per salon)
Add "Instagram API with Instagram Login", connect the salon's professional account, grant
`instagram_business_manage_messages`, subscribe the **messages** webhook field, and put the
Instagram account id + token in businesses.json. Instagram only allows replies within
24 hours, so it gets no reminders.

## 7. Messenger (optional, per salon)
Add the **Messenger** product to the Meta app and connect the salon's Facebook Page.
Grant `pages_messaging` and subscribe the app to the Page's **messages** webhook field.
Set `messenger_page_id` and
`messenger_token_env` in businesses.json, and add the corresponding Page access token to
`.env`. The same `/webhook` callback and Meta app secret are used. The person must have
messaged the Page within the last 24 hours; Messenger does not get appointment reminders.

## 8. Telegram (optional, per salon)
1. Create a bot with BotFather and add its token as `TELEGRAM_TOKEN_LAMSA` (or a separate
   environment variable for each business).
2. Set `telegram_token_env` and `telegram_webhook_secret_env` in that business's
   businesses.json entry. Add both secret values to the host environment.
3. Configure the bot webhook to `https://YOUR-DOMAIN/telegram/lamsa`, using the same secret
   as `TELEGRAM_WEBHOOK_SECRET_LAMSA` for Telegram's `secret_token` via the Bot API
   `setWebhook` method. Subscribe to `message` and `callback_query` updates.
4. Customers must start a private chat with the bot. Telegram inline buttons are supported;
   customers entering their phone number provide it themselves.

## 9. Test before the first client
- Message the number from your own phone: menu appears as a list, book an appointment.
- Owner phone receives the alert. A booking row appears in the Sheet.
- Edit a price in the Sheet; within a minute the bot shows the new price.
- Set `reminder_hour` to the current hour, book for tomorrow, and check the reminder
  arrives with 3 buttons; tap each one.
- Mark a booking `cancelled` in the Sheet; that slot becomes free again.
- Restart the server: confirmed bookings are still in the Sheet.
