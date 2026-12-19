# Architecture / المعمارية

## Overview

```mermaid
flowchart LR
    subgraph Channels["Customer channels"]
        WA["WhatsApp Cloud API"]
        IG["Instagram Messaging"]
        FB["Facebook Messenger"]
        TG["Telegram Bot API"]
    end

    subgraph Webhooks["FastAPI webhooks"]
        META["/webhook<br/>Meta signature verification"]
        TELEGRAM["/telegram/{business_id}<br/>Telegram secret verification"]
        PARSER["Channel parsers"]
    end

    subgraph Core["Conversation and routing"]
        ROUTER["Router<br/>deduplication, sessions, per-customer locks"]
        REGISTRY["Business registry<br/>account to business"]
        ENGINE["Booking engine<br/>menus, availability, booking actions"]
        CHANNELCLIENTS["Channel clients<br/>buttons, lists, messages"]
    end

    subgraph Data["Business data"]
        SETTINGS["Business settings<br/>services and message overrides"]
        BOOKINGS["Bookings<br/>Google Sheets or local JSON"]
    end

    REMINDERS["Reminder worker"]

    WA -->|"signed events"| META
    IG -->|"signed events"| META
    FB -->|"signed events"| META
    TG -->|"secret-protected updates"| TELEGRAM
    META --> PARSER
    TELEGRAM --> PARSER
    PARSER --> ROUTER
    ROUTER --> REGISTRY
    REGISTRY --> ENGINE
    ENGINE <--> SETTINGS
    ENGINE <--> BOOKINGS
    ENGINE --> CHANNELCLIENTS
    CHANNELCLIENTS --> WA
    CHANNELCLIENTS --> IG
    CHANNELCLIENTS --> FB
    CHANNELCLIENTS --> TG
    BOOKINGS --> REMINDERS
    REMINDERS -->|"approved template"| WA
```

## Important runtime notes

- Each incoming event is mapped to a business before it reaches the booking engine.
- WhatsApp and Messenger/Instagram events use Meta's signed `/webhook`; Telegram
  uses a separate endpoint and secret token.
- Booking data is stored in Google Sheets in production. Local JSON storage is
  available for development and tests.
- Conversation sessions, duplicate-event tracking, and booking locks are
  process-local. Run one worker; these are not shared across multiple instances.
- Reminder delivery uses approved WhatsApp templates. Instagram and Messenger
  do not receive scheduled reminders.
- Per-service message overrides take precedence over business-wide text, then
  built-in defaults.

## ملخص بالعربية

- يوجّه `Router` كل رسالة إلى البيزنس الصحيح، ثم يعالجها محرك الحجز.
- تُحمى Webhooks الخاصة بـMeta بالتوقيع، ويُحمى Webhook الخاص بـTelegram بسر
  منفصل.
- تُحفظ الحجوزات في Google Sheets عند التشغيل الفعلي، مع تخزين محلي للتطوير
  والاختبارات.
- الجلسات ومنع التكرار وأقفال الحجوزات داخل ذاكرة العملية؛ لذلك يُستخدم عامل
  تشغيل واحد.
- تُرسل التذكيرات عبر قوالب WhatsApp المعتمدة فقط.
- تتقدم رسالة الخدمة على رسالة البيزنس، ثم النص الافتراضي.
