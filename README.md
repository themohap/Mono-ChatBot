# بوت حجز المواعيد

بوت حجز لمراكز الخدمات، يدعم WhatsApp وInstagram وMessenger وTelegram، مع
تخزين الحجوزات في Google Sheets ورسائل قابلة للتعديل لكل بيزنس وخدمة.

المشروع مرخص بموجب [Apache License 2.0](./LICENSE)، التي تسمح بالاستخدام
والتعديل والتوزيع، بما فيها الاستخدام التجاري، مع الالتزام بشروط الإشعار
والترخيص. تتضمن أيضًا منحًا لبراءات الاختراع، وتُقدّم البرمجية دون ضمان.

> **مهم:** المستودع يحتوي على إعدادات تجريبية فقط. لا ترفع ملفات إعدادات التشغيل
> أو مفاتيح الوصول أو بيانات العملاء إلى GitHub. ملفات الأسرار والبيانات المحلية
> مستبعدة بواسطة `.gitignore` و`.dockerignore`.

## المتطلبات

- Python 3.12 أو Docker.
- دومين عام مع HTTPS للتشغيل الفعلي.
- Google Sheet وحساب خدمة Google (Service Account).
- حسابات Meta والقنوات التي تريد تشغيلها، ورموز وصولها.
- Bot Telegram من BotFather إذا كنت تريد Telegram.

## التشغيل المحلي على Windows

من PowerShell داخل مجلد المشروع:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item settings.example.json settings.json
Copy-Item config.example.json config.json
```

عدّل `settings.json` لبيانات نشاطك. لتجربة المحادثة محليًا:

```powershell
python terminal.py
```

## إعداد Google Sheets

1. أنشئ Google Sheet وService Account، ثم شارك الشيت بصلاحية Editor مع بريد الحساب.
2. احفظ ملف بيانات الاعتماد باسم `service_account.json` في مجلد المشروع؛ لا ترفعه.
3. ضع معرّف الشيت في `config.json`، ثم شغّل:

   ```powershell
   python setup_sheet.py
   ```

4. أدخل رقم المالك في تبويب `Settings`، وعدّل الخدمات والأسعار والنصوص.
5. لكل بيزنس استخدم شيتًا مستقلًا. إعدادات ربط البيزنس موجودة في
   `businesses.json`، انسخه من `businesses.example.json` وعدّل معرّفات القنوات
   ومعرّف الشيت. لا ترفع `businesses.json`.

### رسائل البيزنس والخدمة

- تبويب `Texts` يحتوي النصوص العامة للبيزنس.
- تبويب `Service Messages` يحتوي استثناءات الرسائل لخدمة محددة. استخدم الأعمدة:
  `service_id | key | ar | en`.
- يختار البوت نص الخدمة أولًا، ثم نص البيزنس، ثم النص الافتراضي.
- يجب أن يطابق `service_id` عمود `id` في تبويب `Services`. الخانة الفارغة تعني
  استخدام نص البيزنس.
- يمكن استخدام متغيرات مثل `{name}` و`{service}` و`{price}` و`{day}` و`{time}`
  و`{phone}`.
- قوالب تذكير WhatsApp تظل خاضعة لموافقة Meta ومحددة لكل بيزنس.

## أسرار التشغيل وربط القنوات

انسخ أسماء المتغيرات المطلوبة من `.env.example` إلى إعدادات الأسرار في منصة
الاستضافة. الملف `.env.example` للتوثيق فقط؛ التطبيق لا يحمّل `.env` تلقائيًا.
راجع [DEPLOY.md](./DEPLOY.md) لإعداد Meta وTelegram وWebhooks وقوالب الرسائل.

- Meta: `VERIFY_TOKEN` و`META_APP_SECRET`، ورموز القنوات المستخدمة.
- Telegram: رمز البوت وWebhook secret؛ عنوان Webhook هو
  `https://YOUR-DOMAIN/telegram/{business_id}`.
- WhatsApp يحتاج قوالب Meta معتمدة للتذكيرات وتنبيهات المالك خارج نافذة المحادثة.
- مستخدمو Telegram يجب أن يبدأوا محادثة خاصة مع البوت.

## تشغيل الخادم

على استضافة Python مع متغيرات البيئة وملفات الأسرار مضبوطة:

```powershell
uvicorn webhook:app_from_env --factory --host 0.0.0.0 --port 8000 --workers 1
```

أو ابنِ صورة Docker باستخدام `Dockerfile`. استخدم عاملًا واحدًا حاليًا؛ الجلسات
ومنع الحجز المكرر يعتمدان على ذاكرة العملية. بعد النشر، افحص
`https://YOUR-DOMAIN/health`.
ملفات `businesses.json` و`service_account.json` مستبعدة من صورة Docker عمدًا؛
وفّرها كملفات أسرار مركبة للقراءة فقط داخل الحاوية، أو اضبط مساراتها إلى مواقع
الملفات المركبة.

## الاختبارات

الاختبارات التالية Offline ولا ترسل رسائل حقيقية:

```powershell
python test_bot_offline.py
python test_sheets_offline.py
```

نجاح الاختبارات لا يغني عن إعداد حسابات المنصات واختبار Webhooks الفعلية.

## الملفات التي لا تُرفع

لا ترفع `settings.json` أو `businesses.json` أو `config.json` أو
`service_account.json` أو `.env` أو سجلات الحجوزات. استخدم ملفات `*.example.json`
وقم بضبط القيم الفعلية في بيئة التشغيل الآمنة.
