# Appointment Booking Bot

**English** | [العربية](#arabic-version)

A multi-channel appointment booking bot for service businesses. It supports
WhatsApp, Instagram, Facebook Messenger, and Telegram, stores appointments in
Google Sheets, and supports business-wide and per-service message customization.
See the [architecture diagram](./ARCHITECTURE.md) for the application flow.

This project is licensed under the [Apache License 2.0](./LICENSE). It permits
use, modification, and redistribution, including commercially, subject to the
license conditions. It includes an express patent license and is provided
without warranty.

> **Security:** The repository contains examples only. Never upload production
> settings, access tokens, service-account credentials, or customer/booking data.
> Local secrets and data files are excluded by `.gitignore` and `.dockerignore`.

## Requirements

- Python 3.12 or Docker.
- A public HTTPS domain for production webhooks.
- A Google Sheet and Google service account.
- Meta accounts and credentials for the channels you plan to use.
- A Telegram bot from BotFather if you plan to enable Telegram.

## Local setup on Windows

Run these commands in PowerShell from the project directory:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item settings.example.json settings.json
Copy-Item config.example.json config.json
```

Edit `settings.json` with your business details. To try the conversation locally:

```powershell
python terminal.py
```

## Google Sheets setup

1. Create a Google Sheet and a service account. Share the Sheet with the service
   account email and grant Editor access.
2. Save the service-account key as `service_account.json` in the project folder.
   Never upload it.
3. Put the Sheet ID in `config.json`, then run:

   ```powershell
   python setup_sheet.py
   ```

4. Enter the owner's phone number in the `Settings` tab. Edit services, prices,
   durations, and business messages in the relevant tabs.
5. Use a separate Sheet for each business. Copy `businesses.example.json` to
   `businesses.json`, then configure each business's channel IDs, token-variable
   names, and Sheet ID. Do not upload `businesses.json`.

### Business-wide and per-service messages

- `Texts` contains shared Arabic and English messages for the business.
- `Service Messages` contains optional overrides for one service. Use columns
  `service_id | key | ar | en`.
- The bot resolves text in this order: service override, business `Texts`, then
  built-in default. A blank override inherits the business text.
- `service_id` must match an `id` in the `Services` tab. Supported keys include
  `confirm`, `booked`, `cancelled`, `cancelled_by_customer`, `rescheduled`,
  `reminder_confirmed`, `owner_new_booking`, `owner_rescheduled`, and
  `owner_cancelled`.
- Templates can use values such as `{name}`, `{service}`, `{price}`, `{day}`,
  `{time}`, and `{phone}`.
- WhatsApp reminder templates must be approved by Meta and are configured per
  business, not per service.

For an existing Sheet, create the `Service Messages` tab with the header row
manually. Running `setup_sheet.py` again overwrites `Settings`, `Services`, and
`Texts`.

## Secrets and channel setup

Add the required environment variables from `.env.example` to your hosting
provider's secret settings. `.env.example` is documentation only; the app does
not load a `.env` file automatically. See [DEPLOY.md](./DEPLOY.md) for detailed
Meta, Telegram, webhook, and message-template setup.

- Meta requires `VERIFY_TOKEN`, `META_APP_SECRET`, and the access tokens for the
  channels you enable.
- Telegram requires a bot token and webhook secret. Its webhook URL is
  `https://YOUR-DOMAIN/telegram/{business_id}`.
- WhatsApp requires approved Meta templates for reminders and owner alerts sent
  outside the customer-service window.
- Telegram customers must start a private chat with the bot.
- Instagram and Messenger messaging is subject to Meta's messaging policies and
  time windows.

## Run the server

With environment variables and secret files configured, run:

```powershell
uvicorn webhook:app_from_env --factory --host 0.0.0.0 --port 8000 --workers 1
```

Alternatively, build the included Docker image. Use **one worker** for now:
sessions and booking-conflict protection are held in process memory. Check
`https://YOUR-DOMAIN/health` after deployment.

`businesses.json` and `service_account.json` are intentionally excluded from
the Docker image. Mount them as read-only secret files in the container (for
example at `/app/businesses.json` and `/app/service_account.json`), or configure
their paths to the mounted locations.

## Tests

The offline tests do not send real messages:

```powershell
python test_bot_offline.py
python test_sheets_offline.py
```

Passing offline tests does not replace configuring and testing real platform
accounts and webhooks.

## Files not to upload

Do not upload `settings.json`, `businesses.json`, `config.json`,
`service_account.json`, `.env`, or booking/customer records. Use the
`*.example.json` files as templates and keep production values in secure
environment settings.

---

<a id="arabic-version"></a>
# بوت حجز المواعيد

**العربية** | [English](#appointment-booking-bot)

بوت حجز مواعيد متعدد القنوات لمراكز الخدمات. يدعم WhatsApp وInstagram وMessenger
وTelegram، ويحفظ الحجوزات في Google Sheets، ويتيح تخصيص الرسائل للبيزنس ولكل خدمة.
شاهد [المخطط المعماري](./ARCHITECTURE.md) لفهم مسار الرسائل والحجوزات.

المشروع مرخص بموجب [Apache License 2.0](./LICENSE)، التي تسمح بالاستخدام والتعديل
وإعادة التوزيع، بما فيها الاستخدام التجاري، مع الالتزام بشروط الرخصة. وتتضمن
منحًا صريحًا لبراءات الاختراع، وتُقدّم البرمجية دون ضمان.

> **الأمان:** يحتوي المستودع على أمثلة فقط. لا ترفع إعدادات التشغيل أو مفاتيح
> الوصول أو بيانات Service Account أو بيانات العملاء والحجوزات. ملفات الأسرار
> والبيانات المحلية مستبعدة بواسطة `.gitignore` و`.dockerignore`.

## المتطلبات

- Python 3.12 أو Docker.
- دومين عام مع HTTPS لاستقبال Webhooks في التشغيل الفعلي.
- Google Sheet وحساب خدمة Google (Service Account).
- حسابات Meta ومفاتيح الوصول للقنوات التي تريد تشغيلها.
- إنشاء بوت Telegram من BotFather إذا كنت تريد تشغيل Telegram.

## الإعداد المحلي على Windows

نفّذ الأوامر التالية في PowerShell من مجلد المشروع:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item settings.example.json settings.json
Copy-Item config.example.json config.json
```

عدّل `settings.json` ببيانات نشاطك. لتجربة المحادثة محليًا:

```powershell
python terminal.py
```

## إعداد Google Sheets

1. أنشئ Google Sheet وحساب خدمة، ثم شارك الشيت مع بريد الحساب بصلاحية Editor.
2. احفظ مفتاح حساب الخدمة باسم `service_account.json` داخل مجلد المشروع؛ لا ترفعه.
3. ضع معرّف الشيت في `config.json`، ثم شغّل:

   ```powershell
   python setup_sheet.py
   ```

4. أدخل رقم المالك في تبويب `Settings`. عدّل الخدمات والأسعار والمدد والرسائل في
   التبويبات المناسبة.
5. استخدم شيتًا مستقلًا لكل بيزنس. انسخ `businesses.example.json` إلى
   `businesses.json`، ثم اضبط معرّفات القنوات وأسماء متغيرات الرموز ومعرّف الشيت.
   لا ترفع `businesses.json`.

### رسائل البيزنس والخدمة

- يحتوي تبويب `Texts` الرسائل العربية والإنجليزية العامة للبيزنس.
- يحتوي تبويب `Service Messages` استثناءات اختيارية لخدمة معينة. استخدم الأعمدة:
  `service_id | key | ar | en`.
- ترتيب اختيار النص: رسالة الخدمة، ثم رسالة البيزنس، ثم النص الافتراضي. الخانة
  الفارغة تستخدم رسالة البيزنس.
- يجب أن يطابق `service_id` قيمة `id` في تبويب `Services`. من المفاتيح المدعومة:
  `confirm` و`booked` و`cancelled` و`cancelled_by_customer` و`rescheduled`
  و`reminder_confirmed` و`owner_new_booking` و`owner_rescheduled` و`owner_cancelled`.
- يمكن استخدام متغيرات مثل `{name}` و`{service}` و`{price}` و`{day}` و`{time}`
  و`{phone}`.
- قوالب تذكير WhatsApp تحتاج موافقة Meta، وتُضبط لكل بيزنس لا لكل خدمة.

إذا كان لديك شيت موجود، أنشئ تبويب `Service Messages` وصف العناوين يدويًا.
تشغيل `setup_sheet.py` مرة أخرى يستبدل محتوى تبويبات `Settings` و`Services` و`Texts`.

## الأسرار وربط القنوات

أضف متغيرات البيئة المطلوبة من `.env.example` إلى إعدادات الأسرار في منصة
الاستضافة. ملف `.env.example` للتوثيق فقط؛ التطبيق لا يحمّل ملف `.env` تلقائيًا.
راجع [DEPLOY.md](./DEPLOY.md) للتفاصيل الخاصة بـMeta وTelegram وWebhooks وقوالب الرسائل.

- Meta يحتاج `VERIFY_TOKEN` و`META_APP_SECRET` ورموز الوصول للقنوات المستخدمة.
- Telegram يحتاج رمز البوت وسر Webhook. رابط Webhook هو
  `https://YOUR-DOMAIN/telegram/{business_id}`.
- يحتاج WhatsApp قوالب Meta معتمدة للتذكيرات وتنبيهات المالك خارج نافذة خدمة العميل.
- يجب أن يبدأ مستخدم Telegram محادثة خاصة مع البوت.
- يخضع Instagram وMessenger لسياسات Meta ونوافذ المراسلة الخاصة بهما.

## تشغيل الخادم

بعد ضبط متغيرات البيئة وملفات الأسرار، شغّل:

```powershell
uvicorn webhook:app_from_env --factory --host 0.0.0.0 --port 8000 --workers 1
```

أو ابنِ صورة Docker المرفقة. استخدم **عاملًا واحدًا** حاليًا؛ الجلسات ومنع
الحجوزات المتعارضة يعتمدان على ذاكرة العملية. بعد النشر، افحص
`https://YOUR-DOMAIN/health`.

ملفا `businesses.json` و`service_account.json` مستبعدان من صورة Docker عمدًا.
وفّرهما كملفات أسرار مركبة للقراءة فقط داخل الحاوية، مثل
`/app/businesses.json` و`/app/service_account.json`، أو اضبط مساراتهما إلى مواقع
الملفات المركبة.

## الاختبارات

الاختبارات التالية Offline ولا ترسل رسائل حقيقية:

```powershell
python test_bot_offline.py
python test_sheets_offline.py
```

نجاح الاختبارات لا يغني عن إعداد حسابات المنصات واختبار Webhooks الفعلية.

## ملفات لا ترفعها

لا ترفع `settings.json` أو `businesses.json` أو `config.json` أو
`service_account.json` أو `.env` أو سجلات الحجوزات والعملاء. استخدم ملفات
`*.example.json` كنماذج، واحفظ القيم الفعلية في بيئة تشغيل آمنة.
