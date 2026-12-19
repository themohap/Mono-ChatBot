"""
Default reply texts for features added after the first version.

The engine looks up each text in the business settings first (settings.json or the
Google Sheet "Texts" tab). If the business has not defined that key, it falls back
to the text below. So older sheets keep working, and setup_sheet.py writes these
into the sheet so the owner can edit them.
"""

DEFAULT_TEXTS = {
    "ar": {
        "list_button": "اختار",
        "service_info_line": "• {name} - {price} جنيه",
        "ask_phone": "ممكن رقم موبايلك للتواصل؟ (مثال: 01012345678)",
        "invalid_phone": "الرقم ده مش مظبوط. ابعت رقم موبايل زي: 01012345678",
        "reminder_confirmed": "تمام، ميعادك متأكد ✅ في انتظارك!",
        "booking_not_found": "مش لاقيين الحجز ده، يمكن اتلغى قبل كده. اكتب قائمة للرجوع.",
        "cancelled_by_customer": "تم إلغاء حجزك. لو حابب تحجز ميعاد تاني اكتب: قائمة",
        "rescheduled": "تم تغيير ميعادك ✅\n{service} يوم {day} الساعة {time}.",
        "owner_cancelled": "❌ حجز اتلغى\nالاسم: {name}\nالموبايل: {phone}\nالخدمة: {service}\nاليوم: {day}\nالساعة: {time}",
        "owner_rescheduled": "🔄 تغيير ميعاد\nالاسم: {name}\nالموبايل: {phone}\nالخدمة: {service}\nمن: {old_day} {old_time}\nإلى: {day} {time}",
        "error": "معلش حصلت مشكلة عندنا. جرب تاني بعد شوية أو اكتب: قائمة",
    },
    "en": {
        "list_button": "Choose",
        "service_info_line": "• {name} - {price} EGP",
        "ask_phone": "Could I have your phone number? (e.g. 01012345678)",
        "invalid_phone": "That number doesn't look right. Please send a phone number like 01012345678",
        "reminder_confirmed": "Great, your appointment is confirmed ✅ See you soon!",
        "booking_not_found": "We couldn't find that booking, it may have been cancelled. Type menu to go back.",
        "cancelled_by_customer": "Your booking has been cancelled. To book another time, type: menu",
        "rescheduled": "Your appointment was changed ✅\n{service} on {day} at {time}.",
        "owner_cancelled": "❌ Booking cancelled\nName: {name}\nPhone: {phone}\nService: {service}\nDay: {day}\nTime: {time}",
        "owner_rescheduled": "🔄 Appointment changed\nName: {name}\nPhone: {phone}\nService: {service}\nFrom: {old_day} {old_time}\nTo: {day} {time}",
        "error": "Sorry, something went wrong on our side. Please try again shortly or type: menu",
    },
}
