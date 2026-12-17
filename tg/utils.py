# -*- coding: utf-8 -*-
"""أدوات مساعدة: تحويل الأرقام العربية، حساب المدد، تطبيع النص للمقارنة، كشف الروابط."""
import re
import unicodedata

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

EMOJI_RE = re.compile(
    "[" "\U0001F300-\U0001FAFF" "\U00002700-\U000027BF" "\U0001F1E6-\U0001F1FF"
    "\U00002600-\U000026FF" "\U00002B00-\U00002BFF" "\U0000FE0F" "\U0000200D" "]"
)

URL_RE = re.compile(
    r"(?:https?://\S+|www\.\S+|t\.me/\S+|telegram\.me/\S+|"
    r"\b[\w.+-]+@[\w-]+\.[\w.]{2,}\b|"
    r"\b[a-z0-9-]+\.(?:com|net|org|io|me|ly|co|info|xyz|link|site|online|app|dev)\b)",
    re.IGNORECASE,
)

USERNAME_RE = re.compile(r"(?<![\w@])@([A-Za-z][A-Za-z0-9_]{3,31})")


def to_int(value, default=0):
    """'١٢٣' أو '123' أو 123.9 → int."""
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip().translate(AR_DIGITS)
    m = re.search(r"-?\d+", s)
    return int(m.group()) if m else default


DURATION_RE = re.compile(r"(\d+)\s*(ث|ثانية|ثواني|د|دقيقة|دقايق|دقائق|س|ساعة|ساعات|ي|يوم|ايام|أيام)?")


def parse_duration(text, default_unit="د"):
    """'10د' → 600، '2 ساعة' → 7200، '3ي' → 259200. بيرجع None لو مفيش رقم."""
    if not text:
        return None
    s = str(text).translate(AR_DIGITS)
    m = DURATION_RE.search(s)
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2) or default_unit
    if unit.startswith("ث"):
        return n
    if unit.startswith("د"):
        return n * 60
    if unit.startswith("س"):
        return n * 3600
    return n * 86400


def is_permanent(text):
    return bool(re.search(r"نهائي|دائم|علطول|مفتوح|للأبد|دائمًا|دايما", text or ""))


def normalize_ar(text):
    """تطبيع للمقارنة: شيل التشكيل، وحّد الألف/الياء/التاء، شيل الترقيم والمسافات الزيادة."""
    if not text:
        return ""
    s = str(text)
    s = s.translate(AR_DIGITS)
    s = re.sub("[\u064B-\u0652\u0670\u0640]", "", s)  # تشكيل وتطويل
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    s = s.replace("ى", "ي").replace("ئ", "ي").replace("ؤ", "و")
    s = s.replace("ة", "ه")
    s = re.sub(r"[^\w\u0621-\u064A0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s.lower()


def count_emojis(text):
    return len(EMOJI_RE.findall(text or ""))


def find_links(text):
    return URL_RE.findall(text or "")


def has_link(text):
    return bool(URL_RE.search(text or ""))


def find_usernames(text):
    return USERNAME_RE.findall(text or "")


def is_emoji_only(text):
    t = (text or "").strip()
    return bool(t) and not EMOJI_RE.sub("", t).strip()


def split_message(text, limit=3900):
    """تيليجرام بيقبل ٤٠٩٦ حرف — بنقسم على أسطر."""
    text = text or ""
    if len(text) <= limit:
        return [text]
    out, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            out.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = line
        else:
            cur = (cur + "\n" + line) if cur else line
    if cur:
        out.append(cur)
    return out


def display_name(user):
    if not user:
        return "عضو"
    name = " ".join(x for x in [(user.get("first_name") or ""), (user.get("last_name") or "")] if x).strip()
    if not name:
        name = user.get("username") or "عضو"
    return name[:64]


def today_key(ts):
    import time
    return time.strftime("%Y-%m-%d", time.gmtime(ts))
