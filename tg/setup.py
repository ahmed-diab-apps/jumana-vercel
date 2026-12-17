# -*- coding: utf-8 -*-
"""صفحة تسليم التوكن: مسار سري، مرة واحدة، ونافذة وقت قصيرة.

ليه موجودة؟ لأن إدخال توكن البوت لازم يعدي من حتة آمنة، ومفيش أي قناة شات
بتنفع للسر ده. الصفحة دي بتاخد التوكن من المتصفح بتاع صاحبه، بتتحقق منه مع
تيليجرام، وبتخزنه في ريبو خاص — ومش بترجّعه لأي حد تاني ولا بتكتبه في اللوج.
"""
import hmac
import html
import json
import logging
import re
import time
import urllib.parse

log = logging.getLogger("tg.setup")

TOKEN_RE = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{30,}$")

PAGE_HEAD = """<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>جومانا — تفعيل البوت</title>
<style>
:root{color-scheme:dark}
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;padding:22px;
background:#0e1116;color:#eef2f7;line-height:1.7}
.card{max-width:520px;margin:6vh auto;background:#161b23;border:1px solid #242c38;
border-radius:16px;padding:22px}
h1{font-size:20px;margin:0 0 6px}
p{color:#a9b4c2;font-size:15px;margin:8px 0}
label{display:block;margin:16px 0 6px;font-size:14px;color:#c8d2df}
input{width:100%%;box-sizing:border-box;padding:13px;border-radius:11px;border:1px solid #2b3542;
background:#0f141b;color:#eef2f7;font-size:15px;direction:ltr;text-align:left}
button{margin-top:16px;width:100%%;padding:14px;border:0;border-radius:11px;background:#2f7cf6;
color:#fff;font-size:16px;font-weight:700}
.ok{color:#7ee787}.bad{color:#ff7b72}.hint{font-size:13px;color:#8b97a6}
code{background:#0f141b;padding:2px 6px;border-radius:6px;direction:ltr;display:inline-block}
</style></head><body><div class="card">"""

PAGE_TAIL = "</div></body></html>"


def page(title, body):
    return PAGE_HEAD + "<h1>%s</h1>%s" % (html.escape(title), body) + PAGE_TAIL


def form_page():
    return page("تفعيل جومانا", """
<p>الصفحة دي بتاخد توكن البوت <b>مرة واحدة بس</b> وبتقفل بعدها.</p>
<form method="post" autocomplete="off">
  <label for="token">التوكن من BotFather</label>
  <input id="token" name="token" type="password" required spellcheck="false"
         autocapitalize="off" autocorrect="off" placeholder="9038639299:AA...">
  <p class="hint">لو عملت Revoke في BotFather، حط التوكن الجديد اللي ظهر لك.
     التوكن بيتخزن مشفّر المسار في مكان خاص، ومش بيظهر تاني لأي حد.</p>
  <button type="submit">فعّل جومانا</button>
</form>""")


def done_page(bot_username):
    return page("تم ✅", """
<p class="ok">التوكن اتقبل وجومانا بقت شغالة.</p>
<p>اسمها على تيليجرام: <code>@%s</code></p>
<p>الصفحة دي اتقفلت خلاص ومش هتشتغل تاني. تقدر تقفل التاب.</p>
""" % html.escape(bot_username or ""))


def gone_page(why="الصفحة دي اتستخدمت خلاص أو انتهت مدتها."):
    return page("الصفحة مقفولة", '<p class="bad">%s</p>' % html.escape(why))


def error_page(msg):
    return page("مش تم", '<p class="bad">%s</p><p class="hint">جرب تاني أو اطلب لينك جديد.</p>'
                % html.escape(msg))


class Setup:
    """منطق الصفحة، منفصل عن WSGI عشان يتختبر لوحده."""

    def __init__(self, key, until, store, get_me, reconfigure=None, clock=time.time,
                 store_key="tg/token.json", used_key="tg/setup.json"):
        self.key = key or ""
        self.until = int(until or 0)
        self.store = store
        self.get_me = get_me
        self.reconfigure = reconfigure
        self.clock = clock
        self.store_key = store_key
        self.used_key = used_key

    # ------------------------------------------------------------ حالة
    def _used(self):
        try:
            info = self.store.get(self.used_key) if self.store else None
        except Exception:  # noqa: BLE001
            info = None
        return info if isinstance(info, dict) else {}

    def key_ok(self, given):
        if not self.key or not given:
            return False
        return hmac.compare_digest(str(given), str(self.key))

    def open_now(self):
        if self._used().get("used"):
            return False
        if self.until and self.clock() > self.until:
            return False
        return bool(self.key)

    # ------------------------------------------------------------ GET
    def get(self, given_key, https=True):
        if not https:
            return 400, page("لازم HTTPS", '<p class="bad">الصفحة دي بتشتغل على HTTPS بس.</p>')
        if not self.key_ok(given_key):
            return 404, page("مش موجود", '<p class="bad">الصفحة دي مش موجودة.</p>')
        if not self.open_now():
            return 410, gone_page()
        return 200, form_page()

    # ------------------------------------------------------------ POST
    def post(self, given_key, raw_body, https=True):
        if not https:
            return 400, page("لازم HTTPS", '<p class="bad">الصفحة دي بتشتغل على HTTPS بس.</p>')
        if not self.key_ok(given_key):
            return 404, page("مش موجود", '<p class="bad">الصفحة دي مش موجودة.</p>')
        if not self.open_now():
            return 410, gone_page()
        try:
            fields = urllib.parse.parse_qs((raw_body or b"").decode("utf-8", "replace"),
                                           keep_blank_values=True)
        except Exception:  # noqa: BLE001
            return 400, error_page("مش قادر أقرا البيانات.")
        token = (fields.get("token") or [""])[0].strip()
        if not TOKEN_RE.match(token or ""):
            return 400, error_page("الشكل مش شبه توكن بوت. انسخ التوكن كامل من BotFather.")
        try:
            me = self.get_me(token)
        except Exception as exc:  # noqa: BLE001
            log.warning("فحص التوكن فشل: %s", str(exc)[:120])
            return 400, error_page("تيليجرام رفض التوكن ده. اتأكد إنه الجديد اللي ظهر بعد Revoke.")
        if not (me or {}).get("id"):
            return 400, error_page("تيليجرام رفض التوكن ده.")
        username = me.get("username") or ""
        record = {"token": token, "bot_id": me.get("id"), "username": username,
                  "set_at": int(self.clock())}
        try:
            if self.store is None:
                raise RuntimeError("no store")
            self.store.put(self.store_key, record)
            self.store.put(self.used_key, {"used": int(self.clock()), "username": username})
        except Exception:  # noqa: BLE001
            log.exception("تخزين التوكن فشل")
            return 500, error_page("التوكن صح بس مش قادر أخزنه. الصفحة لسه شغالة، جرب تاني.")
        log.info("توكن جومانا اتحدث من صفحة التفعيل: @%s", username)
        if self.reconfigure:
            try:
                self.reconfigure(token)
            except Exception:  # noqa: BLE001
                log.exception("إعادة تشغيل جومانا بالتوكن الجديد فشلت")
        return 200, done_page(username)


def load_token(store, key="tg/token.json"):
    """التوكن المخزن (لو موجود) — بيتقرأ عند تشغيل الخدمة."""
    if store is None:
        return ""
    try:
        data = store.get(key)
    except Exception:  # noqa: BLE001
        return ""
    if isinstance(data, dict):
        return (data.get("token") or "").strip()
    return ""


def load_ai_key(store, key="tg/ai.json"):
    """مفتاح Groq المخزن (لو موجود)."""
    if store is None:
        return ""
    try:
        data = store.get(key)
    except Exception:  # noqa: BLE001
        return ""
    if isinstance(data, dict):
        return (data.get("key") or "").strip()
    return ""


def save_ai_key(store, value, key="tg/ai.json", clock=None):
    """بيحفظ مفتاح Groq بعد ما اتأكد إنه شغال."""
    if store is None:
        raise RuntimeError("no store")
    record = {"key": (value or "").strip(), "set_at": int((clock or time.time)())}
    store.put(key, record)
    return True


def telegram_get_me(api_base="https://api.telegram.org"):
    """دالة getMe جاهزة للصفحة (بدون طباعة أي سر)."""
    from .api import Telegram

    def call(token):
        return Telegram(token, api_base=api_base).get_me()

    return call
