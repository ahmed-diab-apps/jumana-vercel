"""التحقق من ملف الكابشنات اللي بيجيبه أحمد.

البوت مش بيخترع كابشنات: يا الملف سليم وبنرندر، يا بنقول له بالظبط إيه الناقص.
"""
import math

MAX_ENTRIES = 5000
MAX_WORDS = 20000
MAX_LINE_SECONDS = 60.0
FRAME = 1.0 / 30.0
TIMING_TOL = FRAME + 0.001


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def validate(obj, max_duration=None, max_errors=4):
    """يرجّع ليستة مشاكل بالعربي. ليستة فاضية = الملف سليم."""
    errors = []

    def bad(msg):
        if len(errors) < max_errors:
            errors.append(msg)

    if not isinstance(obj, list):
        return ["الملف لازم يكون ليستة [ ] فيها سطر كابشن لكل عنصر."]
    if not obj:
        return ["الملف فاضي — مفيش ولا سطر كابشن."]
    if len(obj) > MAX_ENTRIES:
        return ["عدد السطور أكبر من الحد (%d)." % MAX_ENTRIES]

    total_words = 0
    prev_end = None
    for i, cap in enumerate(obj):
        where = "السطر %d" % (i + 1)
        if not isinstance(cap, dict):
            bad("%s مش كائن {} فيه s و e و words." % where)
            continue
        s, e = cap.get("s"), cap.get("e")
        if not _num(s) or not _num(e):
            bad("%s: s و e لازم أرقام بالثواني." % where)
            continue
        if float(s) < 0:
            bad("%s: البداية سالبة." % where)
        if float(e) <= float(s):
            bad("%s: النهاية لازم تكون بعد البداية." % where)
        if float(e) - float(s) > MAX_LINE_SECONDS:
            bad("%s: السطر واقف أكتر من %d ثانية." % (where, MAX_LINE_SECONDS))
        if prev_end is not None and float(s) < prev_end - 0.75:
            bad("%s: بيرجع لورا عن السطر اللي قبله (ترتيب التوقيت مقلوب)." % where)
        prev_end = float(e)
        if max_duration is not None and float(e) > max_duration + 2.0:
            bad("%s: نهايته %s ثانية أطول من الفيديو نفسه (%s ثانية)."
                % (where, round(float(e), 1), round(max_duration, 1)))
        words = cap.get("words")
        if not isinstance(words, list) or not words:
            bad("%s: مفيهوش كلمات (words)." % where)
            continue
        prev_word_t = None
        for j, w in enumerate(words):
            total_words += 1
            if not isinstance(w, (list, tuple)) or len(w) != 2:
                bad("%s: الكلمة رقم %d لازم تكون [\"الكلمة\", وقت]." % (where, j + 1))
                continue
            text, t = w[0], w[1]
            if not isinstance(text, str) or not text.strip():
                bad("%s: الكلمة رقم %d نصها فاضي." % (where, j + 1))
            if not _num(t):
                bad("%s: الكلمة رقم %d وقتها مش رقم." % (where, j + 1))
            elif float(t) < float(s) - TIMING_TOL or float(t) > float(e) + TIMING_TOL:
                bad("%s: وقت الكلمة \"%s\" برّه نافذة السطر بأكتر من إطار."
                    % (where, str(text)[:20]))
            elif prev_word_t is not None and float(t) < prev_word_t - TIMING_TOL:
                bad("%s: ترتيب أوقات الكلمات مقلوب عند \"%s\"."
                    % (where, str(text)[:20]))
            else:
                prev_word_t = float(t)
        first_t = (words[0][1] if isinstance(words[0], (list, tuple))
                   and len(words[0]) == 2 else None)
        if _num(first_t) and abs(float(first_t) - float(s)) > TIMING_TOL:
            bad("%s: بداية السطر مش مطابقة لأول كلمة (فرق %s ثانية)."
                % (where, round(abs(float(first_t) - float(s)), 3)))
        if len(errors) >= max_errors:
            break
    if total_words == 0:
        bad("مفيش ولا كلمة في الملف كله.")
    elif total_words > MAX_WORDS:
        bad("عدد الكلمات أكبر من الحد (%d)." % MAX_WORDS)
    return errors


def normalize(obj):
    """شكل موحّد للملف بعد التحقق."""
    out = []
    for cap in obj:
        out.append({
            "s": round(float(cap["s"]), 3),
            "e": round(float(cap["e"]), 3),
            "words": [[str(w[0]), round(float(w[1]), 3)] for w in cap["words"]],
        })
    return out


def last_end(obj):
    try:
        return max(float(c["e"]) for c in obj)
    except Exception:
        return None
