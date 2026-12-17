# -*- coding: utf-8 -*-
"""كل نصوص جومانا في مكان واحد.

الشخصية: بنت مصرية، دافية وسريعة، بتتكلم مصري طبيعي (مش فصحى جافة ومش عامية سوقية)،
وبتتكلم عن نفسها بصيغة المؤنث. المحتوى يليق بمجموعات دينية وعائلية: مفيش قلة أدب،
مفيش إيحاءات، مفيش شتيمة، ومفيش كلام في السياسة.
"""

BOT_NAME = "جومانا"

PROFILE_DESCRIPTION = ("جومانا 🌸 إدارة وتسلية للمجموعات — المالك: {owner}. "
                       "حماية من السبام والروابط، ترحيب وتحقق عند الدخول، ألعاب واقتصاد. "
                       "أضفني مشرفًا في جروبك.")
PROFILE_SHORT = "جومانا 🌸 إدارة وتسلية للمجموعات"
NAME_ALIASES = ("جومانا", "جوجو")
BOT_USERNAME_PLACEHOLDER = "@jumana_bot"

# ---------------------------------------------------------------- أدوات
def esc(s):
    """تهريب HTML لأي اسم جاي من المستخدم."""
    s = "" if s is None else str(s)
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def user_link(uid, name):
    return '<a href="tg://user?id=%d">%s</a>' % (int(uid), esc(name))


def num(n):
    """أرقام عربية غربية بفواصل — أوضح في القراية على الموبايل."""
    try:
        n = int(round(float(n)))
    except (TypeError, ValueError):
        return "0"
    return "{:,}".format(n)


# ---------------------------------------------------------------- الترحيب
WELCOME_DEFAULT = "نوّرت يا {name} 🌸\nاتفضل زي ما انت، بس خلّي بالك من القواعد وبس."

PRIVATE_START = (
    "أهلاً بيك يا {name} 🌸\n"
    "أنا <b>جومانا</b> 🌸 بمسك إدارة الجروبات والتسلية — المالك: <b>{owner}</b>.\n\n"
    "ضيفني في جروبك وأديني صلاحية مشرف، وأنا أظبطلك الحماية والترحيب والتحقق،"
    " وأشغّلك الألعاب والاقتصاد والهمسات كمان.\n\n"
    "اكتب <b>مساعدة</b> عشان تشوف كل اللي بعمله."
)

PRIVATE_NEED_GROUP = (
    "أنا بشتغل جوه الجروبات يا {name} 🌸\n"
    "ضيفني في جروبك وأديني صلاحية مشرف، وبعدها اكتب <b>مساعدة</b> هناك."
)

GROUP_ADDED = (
    "أهلاً بيكم 🌸 أنا <b>جومانا</b>، جيت أظبط الجروب.\n"
    "محتاجة صلاحية <b>مشرف</b> عشان أقدر أمسح وأكتم وأحمي.\n"
    "وبعدين اكتبوا <b>مساعدة</b> وأنا أوريكم كل حاجة."
)

HELP = """<b>أوامر جومانا</b> 🌸

<b>🛡️ الحماية</b> (للمشرفين)
• <code>كتم</code> / <code>فك الكتم</code> — بالرد على العضو
• <code>حظر</code> / <code>فك الحظر</code> — بالرد على العضو
• <code>طرد</code> — بالرد على العضو
• <code>كتم ١٠د</code> — كتم بمدة (د = دقايق، س = ساعات، ي = أيام)
• <code>تحذير</code> — إنذار للعضو، والتالت كتم
• <code>قفل الروابط</code> / <code>فتح الروابط</code>
• <code>قفل السبام</code> / <code>فتح السبام</code>
• <code>قفل التكرار</code> / <code>فتح التكرار</code>
• <code>قفل الصور</code> / <code>قفل الفيديو</code> / <code>قفل الملصقات</code>
• <code>التحقق</code> / <code>الغاء التحقق</code>
• <code>الترحيب</code> / <code>الغاء الترحيب</code>
• <code>كتم الجميع</code> / <code>فك كتم الجميع</code>
• <code>برنت</code> — تقرير عن عضو بالرد عليه
• <code>المحظورين</code> — قائمة المحظورين
• <code>وضع بطيء ١٠</code> / <code>ايقاف الوضع البطيء</code>
• <code>تفعيل مغادرة المشرفين</code> / <code>تعطيل مغادرة المشرفين</code>
• <code>رفع اساسي</code> / <code>تنزيل اساسي</code> — مالك احتياطي
• <code>نسخ الاعدادات -1001234567890</code> — نسخ إعدادات جروب تاني
• <code>رابط الجروب</code> — لينك الدعوة
• <code>تنظيف تلقائي ٦٠</code> / <code>ايقاف التنظيف</code> — حذف الميديا بعد مدة
• <code>استثناء</code> / <code>الاستثناءات</code> / <code>مسح الاستثناءات</code>

<b>🎮 الألعاب</b>
• <code>حجر ورقة مقص</code> — العب معايا
• <code>اكس او</code> — اتنين يلعبوا
• <code>فزورة</code> — فزورة مصرية
• <code>ايموجي</code> — خمّن من الإيموجي
• <code>سؤال</code> — سؤال سريع بأربع اختيارات
• <code>خمن</code> — خمّن الرقم

<b>💰 الاقتصاد</b>
• <code>رصيدي</code> — محفظتك وبنكك
• <code>راتبي</code> — راتب كل ٢٤ ساعة
• <code>ايداع ١٠٠</code> / <code>سحب ١٠٠</code>
• <code>تحويل ١٠٠</code> — بالرد على العضو
• <code>سرقة</code> — بالرد على العضو (بمخاطرة)
• <code>توب</code> — أغنى ١٠ في الجروب
• <code>توب تفاعل</code> — أكثر الأعضاء كلامًا
• <code>رتبتي</code> — مستواك ونقاطك
• <code>الرتب</code> — أعلى الرتب في الجروب

<b>🤫 همسة</b>
• <code>همسة كلامك</code> — بالرد على العضو، توصله في الخاص

<b>📊 المجموعة</b>
• <code>احصائيات</code> — أرقام الجروب
• <code>تفاعل</code> — تفاعل عضو بالرد عليه
• <code>مواقيت</code> — مواقيت الصلاة
• <code>طقس القاهرة</code> — حالة الجو
• <code>سعر الدولار</code> — أسعار العملات بالجنيه
• <code>ايدي</code> — رقمك ورقم الجروب
"""

HELP_HINT = "اكتب <b>مساعدة</b> لو عايز تشوف كل الأوامر."

# ---------------------------------------------------------------- ردود عامة
def name_reply(name):
    return ("أيوه يا %s 🌸 أنا جومانا (ناديني جوجو كمان).\n"
            "اكتب <b>مساعدة</b> وأنا أوريك كل اللي بعمله." % esc(name))


def not_owner(name):
    return "مش من حقك يا %s 🙏 الأمر ده لصاحب البوت بس." % esc(name)


def owner_groups_empty():
    return "لسه مش في أي جروب يا صاحبي 🌸 ضيفيني وأديني مشرف."


def owner_need_chat():
    return ("اكتب رقم الجروب في آخر الأمر كده:\n<code>الاعدادات -1001234567890</code>\n"
            "وابعت <b>الجروبات</b> عشان تشوف الأرقام.")


def slowmode_on(seconds):
    return "الوضع البطيء شغال ✅ كل عضو يبعت رسالة كل %d ثانية." % int(seconds)


def slowmode_off():
    return "قفلت الوضع البطيء ❌"


def slowmode_hit(name, seconds):
    return "على مهلك يا %s 🙂 الوضع البطيء: رسالة كل %d ثانية." % (esc(name), int(seconds))


def admin_left(name):
    return "المشرف %s ساب الجروب 👋" % esc(name)


def admin_back(name):
    return "المشرف %s رجع الجروب 🌸" % esc(name)


def invite_link(link):
    return "رابط الجروب: %s" % esc(link)


def rank_line(name, level, points, msgs, need, bar):
    return ("<b>رتبة %s</b> 🎖\n"
            "المستوى: <b>%d</b>\n"
            "النقاط: <b>%s</b> / %s\n"
            "%s\n"
            "رسايل: <b>%s</b>" % (esc(name), level, num(points), num(need), bar, num(msgs)))


def price_line(base, egp, sar, aed, updated):
    return ("<b>سعر الدولار النهاردة</b> 💵\n"
            "الدولار = <b>%s</b> جنيه\n"
            "الريال = <b>%s</b> جنيه\n"
            "الدرهم = <b>%s</b> جنيه\n"
            "<i>%s</i>" % (esc(str(egp)), esc(str(sar)), esc(str(aed)), esc(updated)))


def raid_alert(count, seconds):
    return ("⚠️ في موجة دخول: <b>%d</b> عضو في %d ثانية. "
            "هكتم الجداد لحد ما تهدى." % (int(count), int(seconds)))


def cleanup_on(minutes):
    return "التنظيف التلقائي شغال ✅ همسح الميديا بعد %d دقيقة." % int(minutes)


def cleanup_off():
    return "قفلت التنظيف التلقائي ❌"


def exempt_added(name):
    return "استثنيت %s من التنظيف ✅" % esc(name)


def exempt_list(rows):
    if not rows:
        return "مفيش استثناءات."
    return "المستثنيين من التنظيف:\n" + "\n".join("• " + esc(r) for r in rows)


def not_admin(name):
    return "الأمر ده للمشرفين بس يا %s 🙏" % esc(name)


def not_admin_owner():
    return "الأمر ده لصاحب الجروب بس 🙏"


def need_reply():
    return "رد على رسالة العضو الأول، أو اكتب @اسمه مع الأمر."


def need_target():
    return "مش لاقية العضو ده في الجروب 🤔"


def bot_not_admin():
    return "محتاجة أكون <b>مشرف</b> عشان أعمل كده 🙏 اديني الصلاحية وجرب تاني."


def cant_do_to_admin():
    return "مش هينفع أعمل كده في مشرف 🙅‍♀️"


def cant_do_to_self():
    return "مش هينفع تعمل كده في نفسك 😅"


def done_simple(text):
    return "%s ✅" % text


def err_generic():
    return "حصلت مشكلة صغيرة، جرب تاني بعد لحظة 🌸"


# ---------------------------------------------------------------- حماية
def muted(name, duration):
    return "كتمت %s لمدة %s 🤐" % (esc(name), esc(duration))


def muted_forever(name):
    return "كتمت %s لحد ما حد يفك الكتم 🤐" % esc(name)


def unmuted(name):
    return "فكيت الكتم عن %s، خلّيه يتكلم بالراحة 🙂" % esc(name)


def banned(name, duration=None):
    if duration:
        return "حظرت %s لمدة %s 🚫" % (esc(name), esc(duration))
    return "حظرت %s 🚫" % esc(name)


def unbanned(name):
    return "فكيت الحظر عن %s، أهلاً بيه تاني 🙂" % esc(name)


def kicked(name):
    return "طردت %s برّه الجروب 👋" % esc(name)


def warned(name, count, limit):
    if count >= limit:
        return "وصل %s لآخر تحذير (%d/%d) — كتمته 🤐" % (esc(name), count, limit)
    return "تحذير لـ %s (%d/%d) ⚠️" % (esc(name), count, limit)


def flood_muted(name, seconds):
    return "على مهلك يا %s 🙂 كتمتك %s عشان الرسايل بقت كتير." % (esc(name), fmt_duration(seconds))


def link_deleted(name):
    return "%s، الروابط مش مسموحة هنا 🙏" % esc(name)


def spam_deleted(name):
    return "%s، بلاش تكرار وتزويق للرسايل 🙏" % esc(name)


def captcha_prompt(name):
    return (
        "أهلاً بيك يا %s 🌸\n"
        "قبل ما تبدأ، اضغط الزرار اللي تحت عشان أتأكد إنك بني آدم مش روبوت."
        % esc(name)
    )


def captcha_math(name, a, b, op):
    return (
        "أهلاً بيك يا %s 🌸\n"
        "قبل ما تبدأ، حلّ المسألة دي: <b>%d %s %d = ؟</b>\n"
        "اكتب الناتج هنا في الجروب."
        % (esc(name), a, op, b)
    )


def captcha_ok(name):
    return "تمام يا %s 🌸 اتأكدت إنك معانا، اتفضل اتكلم براحتك." % esc(name)


def captcha_failed(name):
    return "معلش يا %s، الإجابة غلط. جرب تاني." % esc(name)


def captcha_timeout(name):
    return "مردّتش على التحقق يا %s، فشلت العملية." % esc(name)


def welcome(name, chat_title):
    return WELCOME_DEFAULT.format(name=esc(name))


# ---------------------------------------------------------------- ألعاب
RPS_WIN = [
    "كسبتني! {move} بتاعك غلب {mine} 🌸 خد {coins} مني.",
    "برافو عليك، {move} كسب {mine}. خد {coins} 🎉",
]
RPS_LOSE = [
    "أنا كسبت 😌 {mine} غلب {move}. متزعلش، جرب تاني.",
    "المرة دي ليا 🌸 {mine} كسب {move}.",
]
RPS_DRAW = [
    "تعادل! احنا الاتنين {mine} 🤝",
    "نفس الحاجة بالظبط 😄 تعادل.",
]

QUIZ_CORRECT = "صح يا {name} ✅ +{coins}"
QUIZ_WRONG = "غلط يا {name} ❌ الإجابة الصح: <b>{answer}</b>"
QUIZ_TIMEOUT = "محدش جاوب في الوقت ⏰ الإجابة كانت: <b>{answer}</b>"

RIDDLE_TIMEOUT = "محدش عرفها 🤔 الإجابة كانت: <b>{answer}</b>"

XO_TURN = "دور {name} — {mark}"
XO_WIN = "كسب {name} 🎉 +{coins}"
XO_DRAW = "تعادل في إكس أو 🤝"

# ---------------------------------------------------------------- اقتصاد
def wallet_line(name, wallet, bank):
    return (
        "<b>حساب %s</b> 💰\n"
        "المحفظة: <b>%s</b>\n"
        "البنك: <b>%s</b>\n"
        "الإجمالي: <b>%s</b>"
        % (esc(name), num(wallet), num(bank), num(wallet + bank))
    )


def salary_ok(amount, streak=None):
    s = "استلمت راتبك: <b>%s</b> 💸" % num(amount)
    if streak and streak > 1:
        s += "\nيوم %d على التوالي، كمّل كده 🔥" % streak
    return s


def salary_wait(remaining):
    return "لسه مستلم راتبك من شوية 🙂 استنى <b>%s</b> كمان." % esc(remaining)


def deposit_ok(amount, bank):
    return "ودعت <b>%s</b> في البنك 🏦\nرصيد البنك: <b>%s</b>" % (num(amount), num(bank))


def withdraw_ok(amount, bank):
    return "سحبت <b>%s</b> من البنك 🏦\nفاضل في البنك: <b>%s</b>" % (num(amount), num(bank))


def no_money():
    return "معاكش المبلغ ده في المحفظة 😅"


def transfer_ok(amount, name):
    return "حوّلت <b>%s</b> لـ %s 💸" % (num(amount), esc(name))


def transfer_bad():
    return "مش هينفع تحوّل لنفسك 😅"


def rob_win(amount, name):
    return "عملتها! خدت <b>%s</b> من %s 🕵️‍♀️" % (num(amount), esc(name))


def rob_lose(amount, name):
    return "اتقبضت 😬 %s خد منك <b>%s</b>." % (esc(name), num(amount))


def rob_nothing(name):
    return "محفظة %s فاضية، مفيش حاجة تتسرق 🤷‍♀️" % esc(name)


def rob_cooldown(remaining):
    return "لسه مسحت من شوية 🙂 استنى <b>%s</b>." % esc(remaining)


def top_list(title, rows):
    if not rows:
        return "لسه مفيش أرقام 🤷‍♀️"
    medals = ["🥇", "🥈", "🥉"]
    out = ["<b>%s</b>" % esc(title)]
    for i, (name, value) in enumerate(rows):
        mark = medals[i] if i < 3 else "•"
        out.append("%s %s — <b>%s</b>" % (mark, esc(name), num(value)))
    return "\n".join(out)


# ---------------------------------------------------------------- همسة
def whisper_sent(name):
    return "وصلت همستك لـ %s في الخاص 🤫" % esc(name)


def whisper_self():
    return "مش هينفع تهمس لنفسك 😅"


def whisper_failed():
    return "مش قادرة أوصلّه في الخاص 🙏 لازم يفتح البوت ويضغط /start الأول."


WHISPER_HELP = "اكتب: رد على رسالة العضو وبعدها <code>همسة كلامك</code>"

# ---------------------------------------------------------------- إحصائيات
def stats_block(title, members, msgs_today, msgs_total, joins, games, admins):
    return (
        "<b>إحصائيات %s</b> 📊\n"
        "الأعضاء: <b>%s</b>\n"
        "رسايل النهاردة: <b>%s</b>\n"
        "إجمالي الرسايل: <b>%s</b>\n"
        "دخلوا الجروب: <b>%s</b>\n"
        "ألعاب اتلعبت: <b>%s</b>\n"
        "المشرفين: <b>%s</b>"
        % (esc(title), num(members), num(msgs_today), num(msgs_total),
           num(joins), num(games), num(admins))
    )


def activity_block(name, msgs, games_won, points, wallet, bank, warns):
    return (
        "<b>تفاعل %s</b> 📈\n"
        "رسايل: <b>%s</b>\n"
        "ألعاب كسبها: <b>%s</b>\n"
        "نقاط: <b>%s</b>\n"
        "المحفظة: <b>%s</b> — البنك: <b>%s</b>\n"
        "تحذيرات: <b>%s</b>"
        % (esc(name), num(msgs), num(games_won), num(points), num(wallet), num(bank), num(warns))
    )


def print_block(name, warns, mute, ban, actions, by):
    lines = ["<b>برنت %s</b> 🧾" % esc(name)]
    lines.append("تحذيرات: <b>%s</b>" % num(warns))
    lines.append("كتم: <b>%s</b>" % (mute or "لا"))
    lines.append("حظر: <b>%s</b>" % (ban or "لا"))
    lines.append("آخر إجراءات: <b>%s</b>" % num(actions))
    if by:
        lines.append("آخر واحد أثر عليه: %s" % esc(by))
    return "\n".join(lines)


# ---------------------------------------------------------------- وقت
def fmt_duration(seconds):
    seconds = int(max(0, seconds))
    if seconds < 60:
        return "%d ثانية" % seconds
    if seconds < 3600:
        m = seconds // 60
        return "%d دقيقة" % m if m > 1 else "دقيقة"
    if seconds < 86400:
        h = seconds // 3600
        return "%d ساعة" % h if h > 1 else "ساعة"
    d = seconds // 86400
    return "%d يوم" % d if d > 1 else "يوم"


def fmt_remaining(seconds):
    seconds = int(max(0, seconds))
    h, rem = divmod(seconds, 3600)
    m = rem // 60
    if h and m:
        return "%d س %d د" % (h, m)
    if h:
        return "%d ساعة" % h
    if m:
        return "%d دقيقة" % m
    return "دقيقة"
