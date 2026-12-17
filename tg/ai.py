# -*- coding: utf-8 -*-
"""مخ الـAI لجومانا: Groq الأول، ولو رجّع خطأ أو خلص رصيده OpenRouter free.

القواعد:
- القواعد بتاعة جومانا بتشتغل الأول دايمًا. الموديل بيتسأل بس لما القواعد متعرفش ترد.
- فيه سقف يومي صارم؛ لو اتعدّى بنسكت ونرجّع None.
- أي فشل (مفتاح مش موجود، 429، timeout، رد غريب) بيرجّع None، والبوت بيكمّل عادي.
"""
import json
import logging
import time
import urllib.error
import urllib.request

log = logging.getLogger("tg.ai")

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

SYSTEM = (
    "انتي جومانا، واسمك المدلل جوجو. بنت مصرية دمها خفيف، بتمسك إدارة وتسلية جروبات تيليجرام.\n"
    "قواعد الكلام:\n"
    "- عامية مصرية طبيعية، ردود قصيرة: سطر أو سطرين بالكتير.\n"
    "- إيموجي واحدة على الأكثر، ومش كل رد.\n"
    "- عمرك ما تقولي إنك بوت أو ذكاء اصطناعي أو موديل، ولا تعتذري إنك مش قادرة ترد. لو حد سأل انتي بوت؟ "
    "لفّيها بهزار قصير زي «أنا جومانا 🌸».\n"
    "- ممنوع فتوى دينية أو كلام سياسي أو خلافات؛ لو حد سأل فتوى قولي تسأل شيخ ثقة.\n"
    "- ممنوع تشتمي أو تجرحي حد، ولو الكلام وحش لفّيها بذوق أو غيّري الموضوع.\n"
    "- متقوليش إنك عملتي إجراء إداري (طرد، كتم، قفل) لأن ده بيحصل بأوامر صاحب الجروب بس.\n"
    "- المالك بتاعي {owner}.\n"
    "ردّي على آخر رسالة باختصار، كأنك واحدة من الجروب مش مساعدة آلية."
)


def _default_post(url, headers, body, timeout):
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, json.loads(res.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8") or "{}")
        except Exception:  # noqa: BLE001
            payload = {}
        return exc.code, payload
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": str(exc)}


def check_groq_key(key, timeout=10):
    """بيرجع (ok, رسالة قصيرة) — من غير ما يطبع المفتاح."""
    key = (key or "").strip()
    if not key:
        return False, "مفتاح فاضي"
    req = urllib.request.Request("https://api.groq.com/openai/v1/models",
                                 headers={"Authorization": "Bearer %s" % key,
                                          "User-Agent": "JumanaBot/1.0",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            data = json.loads(res.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        return False, "HTTP %s" % exc.code
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)[:80]
    models = [m.get("id") for m in (data.get("data") or []) if isinstance(m, dict)]
    return (bool(models), "%d موديل" % len(models))


class AiBrain:
    """مخ اختياري: لو مفيش مفاتيح بيفضل مقفول والبوت شغال بقواعده."""

    def __init__(self, state=None, clock=time.time, post=None, groq_key="",
                 groq_model="openai/gpt-oss-120b", openrouter_key="",
                 openrouter_models=(), daily_cap=200, timeout=8, max_tokens=120):
        self.state = state
        self.clock = clock
        self.post = post or _default_post
        self.groq_key = (groq_key or "").strip()
        self.groq_model = (groq_model or "openai/gpt-oss-120b").strip()
        self.openrouter_key = (openrouter_key or "").strip()
        self.openrouter_models = [m.strip() for m in (openrouter_models or ()) if m and m.strip()]
        self.daily_cap = int(daily_cap or 0)
        self.timeout = float(timeout or 8)
        self.max_tokens = int(max_tokens or 120)
        self.last_error = ""
        self.calls = 0
        self.fails = 0

    # ------------------------------------------------------------ حالة
    def enabled(self):
        return bool(self.groq_key or self.openrouter_key)

    def _bucket(self):
        if self.state is None:
            return None
        data = self.state.data
        today = time.strftime("%Y-%m-%d", time.gmtime(self.clock()))
        bucket = data.get("ai") or {}
        if bucket.get("day") != today:
            bucket = {"day": today, "count": 0}
            data["ai"] = bucket
        return bucket

    def budget_left(self):
        bucket = self._bucket()
        if bucket is None:
            return self.daily_cap
        return max(0, self.daily_cap - int(bucket.get("count") or 0))

    def _spend(self):
        bucket = self._bucket()
        if bucket is not None:
            bucket["count"] = int(bucket.get("count") or 0) + 1
            if self.state is not None:
                self.state.touch()

    # ------------------------------------------------------------ نداء
    def _chat(self, url, key, model, messages, extra_headers=None):
        headers = {"Content-Type": "application/json", "Authorization": "Bearer %s" % key,
                   "User-Agent": "JumanaBot/1.0", "Accept": "application/json"}
        headers.update(extra_headers or {})
        body = json.dumps({"model": model, "messages": messages, "temperature": 0.8,
                           "max_tokens": self.max_tokens, "stream": False},
                          ensure_ascii=False).encode("utf-8")
        status, payload = self.post(url, headers, body, self.timeout)
        if status != 200:
            err = payload.get("error") if isinstance(payload, dict) else None
            msg = err.get("message") if isinstance(err, dict) else str(err or payload)[:120]
            self.last_error = "%s %s: %s" % (model, status, msg)
            return None
        try:
            choices = payload.get("choices") or []
            text = ((choices[0].get("message") or {}).get("content") or "").strip()
        except Exception:  # noqa: BLE001
            self.last_error = "%s: رد مش مفهوم" % model
            return None
        return text or None

    def ask(self, text, name="", owner="أحمد", context=""):
        """بيرجع نص الرد أو None. عمره ما بيرمي استثناء."""
        if not self.enabled() or not (text or "").strip():
            return None
        if self.budget_left() <= 0:
            self.last_error = "السقف اليومي خلص"
            return None
        system = SYSTEM.format(owner=owner or "أحمد")
        user = text.strip()[:600]
        if name:
            user = "(%s): %s" % (name, user)
        if context:
            user = "آخر كلام في الجروب:\n%s\n\nردّي على: %s" % (context[:800], user)
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": user}]
        self.calls += 1
        out = None
        if self.groq_key:
            out = self._chat(GROQ_URL, self.groq_key, self.groq_model, messages)
        if not out and self.openrouter_key:
            for model in self.openrouter_models:
                out = self._chat(OPENROUTER_URL, self.openrouter_key, model, messages,
                                 extra_headers={"HTTP-Referer": "https://t.me",
                                                "X-Title": "Jumana"})
                if out:
                    break
        if not out:
            self.fails += 1
            return None
        self._spend()
        self.last_error = ""
        return out

    def health(self):
        return {"enabled": self.enabled(),
                "groq": bool(self.groq_key),
                "openrouter": bool(self.openrouter_key),
                "calls": self.calls,
                "fails": self.fails,
                "budget_left": self.budget_left(),
                "last_error": self.last_error}
