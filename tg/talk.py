# -*- coding: utf-8 -*-
"""طبقة الكلام: جومانا بتتفاعل مع الكلام العادي، مش بس الأوامر.

قواعد صارمة عشان ما تبقاش مزعجة:
- بترد بس لو الكلام واضح إنه ليها (نية معروفة، أو منشن، أو رد عليها في آخر ٤٥ ثانية).
- تهدئة لكل عضو، ولكل نية، وسقف للجروب.
- كل الردود متنوعة، ومفيش نفس الرد مرتين ورا بعض لنفس الشخص.
"""
import random
import time

from . import persona as pmod
from .utils import normalize_ar

CAIRO_OFFSET = 2 * 3600

POOLS = {
    "greet_morning": [
        "صباح الفل يا {name} 🌸", "صباح النور يا {name} ☀️", "صباح الورد يا {name} 🌸",
        "صباحك سعيد يا {name} ☀️", "صباح الخير يا {name}، يومك يبقى جميل ☀️",
        "صباح الجمال يا {name} 🌸", "صباحك فل يا {name}، قهوة عدلة إن شاء الله ☕",
        "أهلاً بالصبح يا {name} 🌤", "صباح النشاط يا {name} ☀️",
        "صباحك سكر يا {name} 🌸", "صباح الخير يا {name}، ربنا يفتحها عليك 🌸",
        "يا صباح الفل والياسمين يا {name} 🌼",
    ],
    "greet_evening": [
        "مساء الخير يا {name} 🌸", "مساء الفل يا {name} ✨", "مساء النور يا {name} 🌙",
        "مساء الورد يا {name} 🌸", "مساء الجمال يا {name} ✨",
        "مساءك هادي يا {name} 🌙", "أهلاً بيك في الليلة يا {name} 🌙",
        "مساء الخير يا {name}، ليلة لطيفة 🌸", "مساء السكر يا {name} 🍬",
        "مساء الفل يا {name}، ارتاح شوية ✨",
    ],
    "greet_night": [
        "تصبح على خير يا {name} 🌙", "ليلة سعيدة يا {name} ✨",
        "تصبح على ألف خير يا {name} 🌙", "نوم هادي يا {name} 🌙",
        "تصبح على خير يا {name}، وأحلام حلوة 🌸",
    ],
    "howru": [
        "تمام والحمد لله يا {name} 🌸 وانت عامل إيه؟",
        "كله تمام يا {name} 🌸 المهم انت بخير؟",
        "الحمد لله يا {name} 🌸 شكرًا إنك سألت.",
        "بخير يا {name} 🌸 يومك لطيف؟",
        "زي الفل يا {name} ✨ وانت أخبارك؟",
        "الحمد لله تمام، قاعدة أراقب الجروب 🌸 وانت؟",
        "تمام يا {name}، مش ناقص غير كلامك 🌸",
        "بخير ما دام الجروب كويس 🌸 وانت عامل إيه؟",
        "الحمد لله على كل حال يا {name} 🌸",
        "أنا تمام يا {name}، وأدعي إنك تكون أحسن 🌸",
    ],
    "thanks": [
        "العفو يا {name} 🌸", "تحت أمرك يا {name} 🌸", "ربنا يكرمك يا {name} 🌸",
        "ولا يهمك يا {name} 🌸", "ده واجبي يا {name} 🌸",
        "شكرًا لك انت يا {name} 🌸", "على إيه يا {name}، أنا في الخدمة 🌸",
        "ربنا يبارك فيك يا {name} 🌸", "تسلم انت يا {name} 🌸",
        "أي خدمة يا {name} 🌸",
    ],
    "bye": [
        "في أمان الله يا {name} 🌸", "سلام يا {name}، مستنياك ترجع 🌸",
        "مع السلامة يا {name} 🌸", "أشوفك على خير يا {name} 🌸",
        "بالتوفيق يا {name} 🌸", "سلام يا {name}، خد بالك من نفسك 🌸",
        "يلا ربنا معاك يا {name} 🌸", "في رعاية الله يا {name} 🌸",
    ],
    "compliment": [
        "ده من ذوقك يا {name} 🌸", "ربنا يخليك يا {name} 🌸", "كلك لطف يا {name} ✨",
        "شكرًا يا {name}، كلامك يسعدني 🌸", "انت الأحلى يا {name} 🌸",
        "ربنا يكرمك، بجد 🌸", "خجلتني يا {name} 🌸", "ده شرف ليا يا {name} 🌸",
        "الله يسعدك يا {name} 🌸", "كلامك أحلى من اللي بستحقه 🌸",
    ],
    "tease": [
        "أنا جومانا يا {name} 🌸 وبحاول أكون لطيفة.",
        "معلش يا {name}، ما تخليهالي 🌸",
        "أنا لسه بتعلم يا {name} 🌸",
        "مش هزعل منك يا {name} 🌸",
        "حاضر يا {name}، هحاول أهدي شوية 🌸",
        "خدها براحة يا {name} 🌸 أنا في الخدمة.",
        "خلاص يا {name}، وعد أتكلم أقل 🌸",
        "أنا جومانا يا {name} 🌸 وخلاص.",
    ],
    "joke": [
        "مرة واحد ركب تاكسي وقاله خدني لأقرب مستشفى… الراجل مشّاه لحد المستشفى 😄",
        "واحد بيتكلم مع نفسه، حد دخل قاله بتتكلم مع مين؟ قاله محدش… ومحدش رد 😄",
        "مرة واحد نسي المفتاح وقعد يستنى بره لحد ما جاره رجع 😄",
        "واحد سأل صاحبه: بتحب الشغل ولا الراحة؟ قاله بحب الكلام عنهم بس 😄",
        "واحد قال لصاحبه أنا بحوش… قاله من إمتى؟ قاله من بدري، لسه محوشتش 😄",
        "مرة واحد راح للدكتور قاله كل ما آكل بيحصلي حاجة… قاله ما تاكلش 😄",
        "واحد سأل: عندك ساعة؟ قاله أيوه، بس مش شغالة 😄",
        "أستاذ قال للتلاميذ: اللي يجاوب ياخد درجة… محدش جاوب، خدوا الطباشير 😄",
    ],
    "sad": [
        "متزعلش يا {name} 🌸 ربنا يهوّن عليك.",
        "خير يا {name}؟ لو حابب تحكي أنا سامعة 🌸",
        "ربنا يفرّجها يا {name} 🌸 وابعتلي لو حبيت تتكلم.",
        "متضايق ليه يا {name}؟ الدنيا كده وبتعدي 🌸",
        "الدنيا فيها ضيق وفرج يا {name}، وربنا كريم 🌸",
        "خد نفس عميق يا {name}، وبكرة أحلى 🌸",
        "أنا موجودة لو حبيت تفضفض يا {name} 🌸",
        "ربنا يصبرك يا {name} ويسعدك 🌸",
        "قوم اتوضى وصلي ركعتين يا {name}، وربنا يريح قلبك 🌸",
        "متخليش الزعل يطول يا {name} 🌸",
    ],
    "congrats": [
        "مبروك يا {name} 🎉 ربنا يتمملك على خير.",
        "ألف مبروك يا {name} 🎉 تستاهل كل خير.",
        "مبروك يا {name} 🌸 عقبال كل حاجة حلوة.",
        "يسعدني الخبر ده يا {name} 🎉",
        "مبروك يا {name}، وربنا يزيدك من فضله 🎉",
        "ألف مبروك يا {name}، فرحت لك بجد 🌸",
        "خبر حلو يا {name} 🎉 ربنا يكمله بخير.",
        "مبروك يا {name}، وعقبال الأفضل 🎉",
    ],
    "whatcando": [
        "باعمل حاجات كتير يا {name} 🌸 حماية من السبام والروابط، ترحيب وتحقق، ألعاب، "
        "اقتصاد وهمي، وهمسات. اكتب <b>مساعدة</b>.",
        "أقدر أحمي الجروب وأرحّب بالأعضاء وأشغّل ألعاب وفلوس وهمية يا {name} 🌸 "
        "اكتب <b>مساعدة</b> وتشوف كل الأوامر.",
        "شغلتي: حماية وترحيب وألعاب واقتصاد 🌸 قولي <b>مساعدة</b> وأنا أشرحلك بالتفصيل.",
        "بمسك الجروب: بمنع الروابط والسبام، برحّب بالجدد، وبشغّل ألعاب 🌸 "
        "اكتب <b>مساعدة</b>.",
        "من شغلي كمان: همسات، إحصائيات، مواقيت الصلاة والطقس 🌸 اكتب <b>مساعدة</b>.",
    ],
    "apology": [
        "ولا يهمك يا {name} 🌸", "معلش يا {name}، عادي 🌸", "خلاص يا {name}، مفيش مشكلة 🌸",
        "متعتذرش يا {name} 🌸", "كله تمام يا {name} 🌸",
    ],
    "laugh": [
        "هههه 🌸", "ربنا يسعدك 🌸", "بتضحك من إيه يا {name}؟ 😄", "ضحكتني معاك 😄",
        "خير يا {name}؟ 😄",
    ],
    "areyoureal": [
        "أنا جومانا 🌸",
        "أنا جومانا، مش حاجة تانية 🌸",
        "أنا جومانا يا {name} 🌸 اسأل عني",
        "أنا جومانا، مش أي حاجة تانية 🌸",
        "خلاص يا {name}، أنا جومانا 🌸",
        "أنا جومانا 🌸 قولي محتاج إيه.",
        "يا {name}، أنا جومانا 🌸 وخلاص.",
        "أنا جومانا، جوجو للصحاب 🌸",
    ],
    "yousleep": [
        "مش بنام يا {name} 🌸 بس برتاح لما الجروب يهدى.",
        "أنا صاحية ٢٤ ساعة يا {name} 🌸",
        "النوم ليكم، أنا شغالة على طول 🌸",
    ],
    "yourage": [
        "أنا لسه جديدة يا {name} 🌸 اتعملت قريب.",
        "عمري صغير يا {name}، بس شغلي كتير 🌸",
        "أنا لسه جديدة يا {name} 🌸",
    ],
    "dua": [
        "ربنا يوفقك يا {name} 🌸",
        "ربنا ييسرلك أمرك يا {name} 🌸",
        "اللهم آمين يا {name}، وربنا يستجيب 🌸",
        "ربنا يفتحها عليك يا {name} 🌸",
    ],
    "fatwa": [
        "مش من حقّي أفتي يا {name} 🙏 اسأل شيخ ثقة.",
        "الفتوى مش شغلتي يا {name} 🌸 اسأل أهل العلم.",
        "الأحسن تسأل شيخ يا {name} 🌸 أنا مش من أهل الفتوى.",
    ],
    "owner_who": [
        "المالك بتاعي <b>{credit}</b> 🌸",
        "أنا تحت إدارة <b>{credit}</b> 🌸",
        "المالك: <b>{credit}</b> 🌸",
    ],
    "botword": [
        "اسمي جومانا يا قمر 🌸",
        "اسمي جوجو 🌸",
        "قولي جوجو وبس 🌸",
        "أنا جومانا 🌸",
        "جوجو يا {name} 🌸",
        "اسمي جومانا، وجوجو للصحاب 🌸",
        "قولي جوجو وبس 🌸",
        "أنا جومانا، تحت أمرك 🌸",
        "ناديني جوجو يا {name} 🌸",
        "أنا جومانا 🌸 مش أي حاجة تانية.",
        "أنا جومانا يا {name}، شرف ليا 🌸",
        "جوجو 🌸 قولي عايز إيه.",
    ],
    "followup": [
        "طيب يا {name} 🌸", "تمام 🌸 قولي أكتر.", "فاهمة يا {name} 🌸",
        "ما تيجي نلعب حاجة يا {name}؟ 🌸", "الله 🌸", "أيوه كده 🌸",
        "كلامك في محله يا {name} 🌸", "كمّل يا {name} 🌸",
    ],
}

# (النية، العبارات) — بتتطبع قبل المقارنة
INTENTS = [
    ("greet_morning", ("صباح الخير", "صباح الفل", "صباحو", "صباح النور", "صباح الورد")),
    ("greet_evening", ("مساء الخير", "مساء الفل", "مساءو", "مساء النور", "مساء الورد")),
    ("greet_night", ("تصبح على خير", "ليلة سعيدة", "نوم هادي")),
    ("howru", ("ازيك", "عامله ايه", "اخبارك", "ازيك يا جوجو", "عاملة ايه", "ازيكم",
               "اخبارك ايه", "انت كويسه", "انتي كويسه", "عامل ايه")),
    ("thanks", ("شكرا", "تسلم", "تسلمي", "ميرسي", "جزاك الله خير", "ربنا يكرمك",
                "تسلم ايدك", "شكرا يا جوجو", "ربنا يخليك")),
    ("bye", ("سلام", "باي", "مع السلامه", "اشوفك بعدين", "يلا باي")),
    ("compliment", ("انتي حلوه", "انتي جميله", "انتي شاطره", "برافو", "تحفه", "جامده",
                    "انتي لطيفه", "كلامك حلو", "انتي رائعه", "انتي ذوق")),
    ("tease", ("انتي روبوت", "انتي بتتكلمي كتير", "انتي مملة", "انتي ازعجتينا",
               "اسكتي", "انتي غبيه", "انتي بتزعجي")),
    ("joke", ("قولي نكته", "نكته", "ضحكيني", "قولي حاجة تضحك", "هزريني", "نكتة")),
    ("sad", ("زعلان", "زعلانه", "تعبان", "مخنوق", "حزين", "مضايق", "مش قادر",
             "مش قادرة", "كاره حياتي", "زعلانه اوي", "دنيتي صعبة")),
    ("congrats", ("مبروك", "نجحت", "اتجوزت", "خطوبتي", "ربنا كرمني", "جبت الدرجة",
                  "اتقبلت", "الحمد لله نجحت", "اتخطبت")),
    ("whatcando", ("بتعرفي تعملي ايه", "بتعملي ايه", "تقدر تعمل ايه", "ايه شغلك",
                   "بتساعدي في ايه", "ايه مميزاتك", "بتعرفي تعملي حاجه")),
    ("apology", ("اسف", "آسف", "معلش", "اعتذر", "انا اسف")),
    ("laugh", ("هههه", "ههههه", "هههههه", "ههه", "😂", "😄")),
    ("areyoureal", ("انتي حقيقيه", "انتي بنت ولا روبوت", "انتي بوت", "انتي انسان"),
     ),
    ("yousleep", ("بتنامي", "بتنامي امتى", "انتي صاحيه", "بتسهري")),
    ("yourage", ("عندك كام سنه", "انتي عندك كام", "عمرك كام")),
    ("dua", ("ادعيلي", "دعاء", "ادعيلي بالتوفيق", "قولي آمين")),
    ("fatwa", ("حكم شرعي", "فتوى", "يجوز ولا لا", "حلال ولا حرام", "هل يجوز")),
    ("owner_who", ("مين احمد", "مين أحمد", "مين صاحب البوت")),
    ("time", ("الساعة كام", "الساعه كام", "الوقت كام", "كام الساعة", "كام الساعه")),
    ("date", ("تاريخ النهاردة", "تاريخ النهارده", "النهاردة كام", "النهارده كام",
              "تاريخ اليوم")),
]


class Talk:
    def __init__(self, rng=None, owner_name="أحمد", clock=time.time,
                 user_cooldown=15, intent_cooldown=45, chat_budget=8,
                 chat_window=300, thread_window=45, thread_turns=2):
        self.rng = rng or random.Random()
        self.persona = pmod.Persona(self.rng, owner_name=owner_name)
        self.owner_credit = self.persona.owner_credit
        self.clock = clock
        self.user_cooldown = user_cooldown
        self.intent_cooldown = intent_cooldown
        self.chat_budget = chat_budget
        self.chat_window = chat_window
        self.thread_window = thread_window
        self.thread_turns = thread_turns
        self._last_user = {}
        self._last_intent = {}
        self._chat_hits = {}
        self._thread = {}
        self._last_reply = {}

    # ------------------------------------------------------------ أدوات
    def _pick(self, key, chat_id, user_id, name, owner):
        options = POOLS.get(key) or []
        if not options:
            return None
        prev = self._last_reply.get((chat_id, user_id))
        pool = [o for o in options if o != prev] or options
        text = self.rng.choice(pool)
        self._last_reply[(chat_id, user_id)] = text
        return text.format(name=name, owner=owner, credit=self.owner_credit)

    def _budget_ok(self, chat_id, now):
        hits = [t for t in self._chat_hits.get(chat_id, []) if now - t <= self.chat_window]
        self._chat_hits[chat_id] = hits
        return len(hits) < self.chat_budget

    def _spend(self, chat_id, user_id, key, now):
        self._chat_hits.setdefault(chat_id, []).append(now)
        self._last_user[(chat_id, user_id)] = now
        self._last_intent[(chat_id, user_id, key)] = now

    @staticmethod
    def match(norm):
        if not norm:
            return None
        text = norm.strip(" !؟?.,،")
        if len(text) > 60:
            return None
        best = None
        for key, phrases in INTENTS:
            for raw in phrases:
                phrase = normalize_ar(raw)
                if len(phrase) < 2:
                    continue
                if text == phrase or (text.startswith(phrase)
                                      and len(text) <= len(phrase) + 14):
                    if best is None or len(phrase) > best[1]:
                        best = (key, len(phrase))
        if best:
            return best[0]
        return pmod.match_intent(norm)

    @staticmethod
    def greeting_for_hour(hour):
        if 4 <= hour < 12:
            return "greet_morning"
        if 12 <= hour < 18:
            return None
        if hour >= 22 or hour < 4:
            return "greet_night"
        return "greet_evening"

    def _clock_line(self, key, name):
        now = self.clock() + CAIRO_OFFSET
        t = time.gmtime(now)
        if key == "time":
            hour = t.tm_hour % 12 or 12
            suffix = "ص" if t.tm_hour < 12 else "م"
            return "الساعة دلوقتي <b>%d:%02d %s</b> بتوقيت القاهرة 🕐" % (hour, t.tm_min, suffix)
        months = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو",
                  "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
        days = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
        return "النهاردة <b>%s %d %s</b> 📅" % (days[t.tm_wday], t.tm_mday,
                                                months[t.tm_mon - 1])

    # ------------------------------------------------------------ القرار
    def consider(self, msg, norm, name, user_id, chat_id, mentioned=False):
        """بيرجع نص الرد أو None لو الأحسن تسكت."""
        now = self.clock()
        last = self._last_user.get((chat_id, user_id))
        if last is not None and now - last < self.user_cooldown:
            return None
        if not self._budget_ok(chat_id, now):
            return None

        key = self.match(norm)
        if key is None and norm:
            tokens = set(norm.split())
            if tokens & {"بوت", "البوت", "بوتك", "بوتنا"}:
                key = "botword"
        if key is None and mentioned:
            key = "mention"

        if key is None:
            thread = self._thread.get((chat_id, user_id))
            if thread and now - thread["at"] <= self.thread_window \
                    and thread["turns"] < self.thread_turns \
                    and 0 < len((norm or "").split()) <= 6:
                key = "followup"
                self._thread[(chat_id, user_id)] = {"at": now, "turns": thread["turns"] + 1}
            else:
                return None

        if key not in ("followup", "mention"):
            stamp = self._last_intent.get((chat_id, user_id, key))
            if stamp is not None and now - stamp < self.intent_cooldown:
                return None

        text = self._reply_for(key, msg, name, chat_id, user_id)
        if not text:
            return None
        self._spend(chat_id, user_id, key, now)
        if key != "followup":
            self._thread[(chat_id, user_id)] = {"at": now, "turns": 0}
        return text

    def _reply_for(self, key, msg, name, chat_id, user_id):
        owner = self.persona.owner_name
        if key in ("time", "date"):
            return self._clock_line(key, name)
        if key == "mention":
            return self.persona.pick("name", chat_id, user_id, name, now=self.clock())
        if key in pmod.REPLIES:
            return self.persona.pick(key, chat_id, user_id, name, now=self.clock())
        if key == "greet":
            hour = int((((msg.get("date") or self.clock()) + CAIRO_OFFSET) % 86400) // 3600)
            key = self.greeting_for_hour(hour) or "howru"
        return self._pick(key, chat_id, user_id, name, owner)
