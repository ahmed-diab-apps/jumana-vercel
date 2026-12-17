"""توكنات رفع لمرة واحدة (بديل مؤقت لمفتاح UPLOAD_KEY).

التوكن بيتخزن في الريبو كـ sha256 بس (مش القيمة نفسها)، وبيبقى صالح لمدة
محددة، وبيتحرق بعد أول رفع بيكمل (commit) أو لما ينتهي وقته.
"""
import hashlib
import secrets
import threading
import time

KEY = "upload_tokens.json"
DEFAULT_TTL = 2 * 60 * 60  # ساعتين
_LOCK = threading.Lock()


def _h(tok):
    return hashlib.sha256((tok or "").encode("utf-8")).hexdigest()


def _alive(store):
    data = store.get(KEY) or {}
    toks = data.get("tokens") or {}
    now = time.time()
    return {k: v for k, v in toks.items() if float(v.get("expires_at", 0)) > now}


def issue(store, ttl_seconds=DEFAULT_TTL, note=""):
    """يعمل توكن جديد ويرجعه (القيمة الخام مش بتتخزن)."""
    tok = "upt_" + secrets.token_urlsafe(32)
    with _LOCK:
        toks = _alive(store)
        now = time.time()
        toks[_h(tok)] = {"created_at": now,
                         "expires_at": now + int(ttl_seconds),
                         "note": (note or "")[:120]}
        store.put(KEY, {"tokens": toks})
    return tok


def valid(store, tok):
    if not tok:
        return False
    with _LOCK:
        toks = _alive(store)
    return _h(tok) in toks


def burn(store, tok):
    """يمسح التوكن بعد الاستخدام. بيرجع True لو كان موجود."""
    if not tok:
        return False
    with _LOCK:
        toks = _alive(store)
        h = _h(tok)
        if h not in toks:
            return False
        toks.pop(h)
        store.put(KEY, {"tokens": toks})
    return True
