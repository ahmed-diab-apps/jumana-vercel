"""خدمة الويبهوك: WSGI على stdlib بس.

مسارات:
  GET  /webhook            تحقق Meta (hub.challenge)
  POST /webhook            رسايل واتساب (توقيع X-Hub-Signature-256)
  POST /internal/callback  الرندر بيرجع بالحالة (HMAC بمفتاح مشترك)
  GET  /health             حالة الخدمة وقفل التصميم
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import queue
import re
import threading
import time
import urllib.parse

from . import config as configmod
from . import downloader as dlmod
from . import upload_tokens as tokmod
from . import uploads as upmod
from . import design as designmod
from .bot import Bot
from .gh import GitHub
from .store import FileStore, GitHubStore
from .whatsapp import WhatsApp

log = logging.getLogger("app")

VERSION = "1.3.3"

PRIVACY_HTML = """<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<title>سياسة الخصوصية - Montage Bot</title>
<style>body{font-family:system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 16px;line-height:1.7;color:#111}</style>
</head><body>
<h1>سياسة الخصوصية - Montage Bot</h1>
<p>Montage Bot تطبيق شخصي لمستخدم واحد فقط (صاحبه). بيشتغل على واتساب، وبيرد على رسايل صاحبه بس.</p>
<h2>إيه البيانات اللي بتتم معالجتها</h2>
<ul>
<li>الفيديو وملف الكابشنات اللي بيتبعتوا للبوت، عشان يتعمل المونتاج.</li>
<li>معرّفات رسايل واتساب (عشان منكررش نفس الرسالة) وحالة كل شغلانة.</li>
</ul>
<h2>فين بتتخزن</h2>
<ul>
<li>الفيديو الأصلي بيتنزّل مؤقتًا على سيرفر الرندر وبيتمسح بعد ما الشغلانة تخلص.</li>
<li>الملف النهائي (الماستر) بيتحفظ في حساب Google Drive بتاع صاحب التطبيق نفسه، وهو الوحيد اللي بيوصله.</li>
<li>حالة الشغلانة (من غير الفيديو) بتتخزن في ريبو خاص على GitHub بتاع صاحب التطبيق.</li>
</ul>
<h2>مين بيشوف البيانات</h2>
<p>صاحب التطبيق بس. مفيش مشاركة مع أي طرف تالت، ومفيش نشر على أي منصة، ومفيش إعلانات ومفيش تحليلات.</p>
<h2>الخدمات المستخدمة</h2>
<p>WhatsApp Cloud API (Meta) لاستلام وارسال الرسايل، وGoogle Drive API لتخزين الملف النهائي في حساب صاحب التطبيق، وGitHub لتشغيل الرندر وتخزين حالة الشغل.</p>
<h2>الحذف</h2>
<p>صاحب التطبيق يقدر يمسح أي ملف من الـ Drive بتاعه في أي وقت، وكذلك يمسح حالة الشغل من الريبو. الفيديو الأصلي مش بيتحفظ بعد انتهاء الرندر.</p>
<h2>التواصل</h2>
<p>ahmedalgbroot@gmail.com</p>
<p style="color:#666">English summary: this is a single-user personal tool. It processes the video and captions the owner sends over WhatsApp, renders a montage, stores the final file only in the owner's own Google Drive, keeps job metadata in the owner's private GitHub repo, and shares nothing with anyone else. Contact: ahmedalgbroot@gmail.com</p>
</body></html>"""


DL_HTML = """<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>تنزيل من يوتيوب</title>
<style>
:root{color-scheme:dark}
body{font-family:system-ui,-apple-system,sans-serif;margin:0;padding:18px;background:#0d0f14;color:#eee}
h1{font-size:20px;margin:6px 0 14px}
.card{background:#161a22;border-radius:14px;padding:16px;margin-bottom:14px}
input,select,button{font:inherit;width:100%;box-sizing:border-box;border-radius:10px;border:1px solid #2a3140;background:#0f131a;color:#eee;padding:12px;margin:6px 0}
button{background:#1f6feb;border:0;font-weight:600}
button.ghost{background:#222a36}
.row{display:flex;gap:8px}
.row>*{flex:1}
.small{font-size:13px;color:#9aa4b2;line-height:1.6}
.bar{height:8px;background:#222a36;border-radius:6px;overflow:hidden;margin:10px 0}
.bar>i{display:block;height:100%;width:0;background:#1f6feb;transition:width .3s}
a.dl{display:block;text-align:center;background:#238636;color:#fff;text-decoration:none;padding:14px;border-radius:12px;font-weight:700;margin-top:10px}
.err{color:#ff7b72}
</style></head><body>
<h1>تنزيل من يوتيوب</h1>
<div class="card">
  <input id="url" placeholder="الصق لينك الفيديو" inputmode="url" autocomplete="off">
  <div class="row">
    <select id="q">
      <option value="1080">1080p (أعلى جودة mp4)</option>
      <option value="720">720p (نت أخف)</option>
      <option value="audio">صوت فقط m4a</option>
    </select>
    <button class="ghost" id="probe">اعرف الحجم</button>
  </div>
  <div class="small" id="info">الحجم هيظهر هنا قبل التنزيل.</div>
  <button id="go">نزّل على الموبايل</button>
</div>
<div class="card">
  <div class="small" id="status">جاهز.</div>
  <div class="bar"><i id="bar"></i></div>
  <div id="out"></div>
</div>
<div class="small">الملف بينزل على جهازك من غير أي تسجيل دخول، ومش بيتحفظ على أي درايف.</div>
<script>
const $=id=>document.getElementById(id);
const fmt=n=>!n?"مش معروف":(n>1048576?(n/1048576).toFixed(1)+" ميجا":Math.round(n/1024)+" كيلو");
$("probe").onclick=async()=>{
  const url=$("url").value.trim(); if(!url){$("info").textContent="حط اللينك الأول.";return;}
  $("info").textContent="بجيب البيانات…";
  try{
    const r=await fetch("dl/probe",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url})});
    const j=await r.json();
    if(!r.ok){$("info").innerHTML='<span class="err">'+(j.error||"فشل")+'</span>';return;}
    const s=j.sizes||{};
    $("info").innerHTML="<b>"+(j.title||"")+"</b><br>1080p: "+fmt(s["1080"])+" · 720p: "+fmt(s["720"])+" · صوت: "+fmt(s.audio);
  }catch(e){$("info").innerHTML='<span class="err">مش قادر أجيب البيانات</span>';}
};
$("go").onclick=async()=>{
  const url=$("url").value.trim(); if(!url){$("status").textContent="حط اللينك الأول.";return;}
  $("out").innerHTML=""; $("bar").style.width="0"; $("status").textContent="بدأت…";
  const r=await fetch("dl",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url,quality:$("q").value})});
  const j=await r.json();
  if(!r.ok){$("status").innerHTML='<span class="err">'+(j.error||"فشل")+'</span>';return;}
  const id=j.id;
  const tick=async()=>{
    const s=await (await fetch("dl/status?id="+id)).json();
    if(s.status==="ready"){
      $("bar").style.width="100%";
      $("status").textContent="جاهز: "+s.filename+" ("+fmt(s.bytes)+")";
      $("out").innerHTML='<a class="dl" href="dl/file?id='+id+'">نزّل الملف على الموبايل</a>';
      return;
    }
    if(s.status==="failed"){$("status").innerHTML='<span class="err">'+(s.error||"فشل")+'</span>';return;}
    $("bar").style.width=Math.round((s.progress||0)*100)+"%";
    $("status").textContent="بنزّل… "+Math.round((s.progress||0)*100)+"%";
    setTimeout(tick,1500);
  };
  tick();
};
</script></body></html>"""


def _dl_auth_ok(environ):
    user = os.environ.get("DL_USER", "")
    password = os.environ.get("DL_PASS", "")
    if not user or not password:
        return False
    header = environ.get("HTTP_AUTHORIZATION", "")
    if not header.startswith("Basic "):
        return False
    try:
        raw = base64.b64decode(header.split(" ", 1)[1]).decode("utf-8")
    except Exception:  # noqa: BLE001
        return False
    got_user, _, got_pass = raw.partition(":")
    return (hmac.compare_digest(got_user, user)
            and hmac.compare_digest(got_pass, password))

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MAX_BODY = 1 << 20  # 1MB كفاية جدًا لـ payload واتساب
PUBLIC_BASE = os.environ.get("PUBLIC_BASE_URL",
                             "https://montage-bot-4fj9.onrender.com").rstrip("/")
UPLOAD_CORS = [("Access-Control-Allow-Origin", "*"),
               ("Access-Control-Allow-Methods", "POST, PUT, OPTIONS"),
               ("Access-Control-Allow-Headers", "content-type,x-upload-key"),
               ("Access-Control-Max-Age", "86400")]


class App:
    def __init__(self, env, workers=2):
        self.env = env
        self.q = queue.Queue(maxsize=200)
        self.workers = workers
        self._started = False
        self._lock = threading.Lock()
        self._start_workers()

    # ------------------------------------------------------------- workers
    def _start_workers(self):
        if self._started:
            return
        self._started = True
        for i in range(self.workers):
            t = threading.Thread(target=self._loop, name="worker-%d" % i, daemon=True)
            t.start()

    def _loop(self):
        while True:
            item = self.q.get()
            try:
                kind, data = item
                if kind == "webhook":
                    self.env["bot"].handle_webhook(data)
            except Exception:
                log.exception("شغل في الخلفية فشل")
            finally:
                self.q.task_done()

    def submit(self, kind, data):
        try:
            self.q.put_nowait((kind, data))
            return True
        except queue.Full:
            log.error("الطابور مليان — الرسالة اتجوهلت")
            return False

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _body(environ):
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY:
            return None
        return environ["wsgi.input"].read(length) if length else b""

    @staticmethod
    def _json(start_response, status, obj, extra_headers=None):
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        headers = [("Content-Type", "application/json; charset=utf-8"),
                   ("Content-Length", str(len(payload)))]
        headers += extra_headers or []
        start_response(status, headers)
        return [payload]

    def _text(self, start_response, status, text, ctype="text/plain; charset=utf-8"):
        payload = text.encode("utf-8")
        start_response(status, [("Content-Type", ctype),
                                ("Content-Length", str(len(payload)))])
        return [payload]

    @staticmethod
    def verify_signature(secret, raw, header):
        if not secret or not header or not header.startswith("sha256="):
            return False
        expected = hmac.new(secret.encode("utf-8"), raw or b"", hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, header.split("=", 1)[1].strip().lower())

    @staticmethod
    def verify_callback(secret, raw, signature, timestamp):
        """نفس صيغة التوقيع اللي الرندر بيبعته: HMAC(secret, ts + '.' + body)."""
        if not secret or not signature or not timestamp:
            return False, "missing"
        try:
            age = abs(time.time() - float(timestamp))
        except (TypeError, ValueError):
            return False, "bad_timestamp"
        if age > 900:
            return False, "stale"
        signed = ("%s.%s" % (timestamp, (raw or b"").decode("utf-8"))).encode("utf-8")
        expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
        sig = signature.split("=", 1)[1] if signature.startswith("sha256=") else signature
        if hmac.compare_digest(expected, sig.strip().lower()):
            return True, "ok"
        return False, "bad_signature"

    # ------------------------------------------------------------- WSGI
    def __call__(self, environ, start_response):
        path = (environ.get("PATH_INFO") or "/").rstrip("/") or "/"
        method = (environ.get("REQUEST_METHOD") or "GET").upper()
        try:
            if path == "/webhook" and method == "GET":
                return self.get_verify(environ, start_response)
            if path == "/webhook" and method == "POST":
                return self.post_webhook(environ, start_response)
            if path == "/internal/callback" and method == "POST":
                return self.post_callback(environ, start_response)
            if path == "/tg/hook":
                if method in ("GET", "HEAD"):
                    return self._text(start_response, "200 OK", "jumana")
                if method == "POST":
                    return self.post_tg(environ, start_response)
            if path.startswith("/tg/setup/"):
                return self.tg_setup(environ, start_response, path, method)
            if path == "/tg/aikey-ui":
                return self.tg_aikey_ui(environ, start_response)
            if path.startswith("/tg/aikey/"):
                return self.tg_aikey(environ, start_response, path, method)
            if path.startswith("/tg/recent/"):
                return self.tg_recent(environ, start_response, path)
            if path in ("/health", "/healthz") and method == "GET":
                return self.get_health(environ, start_response)
            if path == "/privacy" and method == "GET":
                return self._text(start_response, "200 OK", PRIVACY_HTML,
                                  ctype="text/html; charset=utf-8")
            if path in ("/nazzel.apk", "/nazzel"):
                if method != "GET":
                    return self._json(start_response, "405 Method Not Allowed",
                                      {"error": "method"})
                return self.get_static_apk(environ, start_response)
            if path in ("/apps/upload", "/apps/upload/commit", "/apps/upload/status"):
                return self.handle_upload(environ, start_response, method, path)
            if path.startswith("/dl"):
                if not _dl_auth_ok(environ):
                    return self._unauthorized(start_response)
                if path == "/dl" and method == "GET":
                    return self._text(start_response, "200 OK", DL_HTML,
                                      ctype="text/html; charset=utf-8")
                if path == "/dl/probe" and method == "POST":
                    return self.post_dl_probe(environ, start_response)
                if path == "/dl" and method == "POST":
                    return self.post_dl_start(environ, start_response)
                if path == "/dl/status" and method == "GET":
                    return self.get_dl_status(environ, start_response)
                if path == "/dl/file" and method == "GET":
                    return self.get_dl_file(environ, start_response)
                return self._json(start_response, "404 Not Found", {"error": "not found"})
            if method in ("GET", "HEAD", "OPTIONS"):
                served = self.get_static(environ, start_response, path,
                                         head=(method == "HEAD"), options=(method == "OPTIONS"))
                if served is not None:
                    return served
            if path == "/" and method == "GET":
                return self._text(start_response, "200 OK", "montage bot %s" % VERSION)
            return self._json(start_response, "404 Not Found", {"error": "not found"})
        except Exception as exc:  # ما نسيبش استثناء يطلع للسيرفر
            log.exception("خطأ غير متوقع في %s %s", method, path)
            return self._json(start_response, "500 Internal Server Error",
                              {"error": str(exc)[:300]})

    # ------------------------------------------------------------- uploads
    def _upload_auth(self, environ):
        """بيرجع ("key"|"token"|None) حسب الهيدر: المفتاح الدائم أو توكن لمرة واحدة."""
        got = (environ.get("HTTP_X_UPLOAD_KEY") or "").strip()
        if not got:
            return None
        want = (os.environ.get("UPLOAD_KEY") or self.env["secrets"].get("upload_key") or "").strip()
        if want and hmac.compare_digest(want, got):
            return "key"
        try:
            if tokmod.valid(self.env["store"], got):
                return "token"
        except Exception:  # noqa: BLE001
            log.exception("فحص توكن الرفع فشل")
        return None

    def handle_upload(self, environ, start_response, method, path):
        """رفع ملفات كبيرة على /apps/ (محمي بمفتاح في الهيدر)."""
        if method == "OPTIONS":
            start_response("204 No Content", UPLOAD_CORS + [("Content-Length", "0")])
            return [b""]
        qs = urllib.parse.parse_qs(environ.get("QUERY_STRING") or "")
        name = upmod.safe_name((qs.get("name") or [""])[0])
        if not name:
            return self._json(start_response, "400 Bad Request",
                              {"ok": False, "error": "اسم الملف مش صح"}, UPLOAD_CORS)
        auth = self._upload_auth(environ)
        if not auth:
            return self._json(start_response, "401 Unauthorized",
                              {"ok": False, "error": "المفتاح غلط أو ناقص"}, UPLOAD_CORS)
        tok = (environ.get("HTTP_X_UPLOAD_KEY") or "").strip() if auth == "token" else None
        if path == "/apps/upload/status":
            return self._upload_status(start_response, name)
        if path == "/apps/upload/commit" or (qs.get("commit") or [""])[0] in ("1", "true", "yes"):
            return self._finish_upload(start_response, name, tok)
        if method == "PUT":
            try:
                offset = int((qs.get("offset") or ["0"])[0])
            except ValueError:
                offset = 0
            try:
                res, code = upmod.append(name, offset, environ["wsgi.input"])
            except ValueError as exc:
                return self._json(start_response, "413 Payload Too Large",
                                  {"ok": False, "error": str(exc)}, UPLOAD_CORS)
            return self._json(start_response, "200 OK" if code == 200 else "409 Conflict",
                              res, UPLOAD_CORS)
        if method != "POST":
            return self._json(start_response, "405 Method Not Allowed",
                              {"ok": False, "error": "method"}, UPLOAD_CORS)
        try:
            got = upmod.receive(name, environ["wsgi.input"])
        except ValueError as exc:
            return self._json(start_response, "413 Payload Too Large",
                              {"ok": False, "error": str(exc)}, UPLOAD_CORS)
        log.info("upload: استلمت %s (%d بايت)", name, got)
        return self._finish_upload(start_response, name, tok)

    def _upload_status(self, start_response, name):
        """قد إيه اتحفظ من الأجزاء — عشان الرفع يكمّل من غير ما يعيد كل حاجة."""
        src = upmod.raw_path(name)
        if not os.path.exists(src):
            return self._json(start_response, "404 Not Found",
                              {"ok": False, "error": "مفيش ملف مرفوع بالاسم ده"},
                              UPLOAD_CORS)
        size = os.path.getsize(src)
        per = upmod.part_bytes()
        total = max(1, (size + per - 1) // per)
        done = 0
        try:
            prog = self.env["store"].get(upmod.progress_key(name)) or {}
            done = len(prog.get("done") or {})
        except Exception:  # noqa: BLE001
            pass
        return self._json(start_response, "200 OK",
                          {"ok": True, "received": size, "parts_total": total,
                           "parts_done": done, "part_bytes": per}, UPLOAD_CORS)

    def _finish_upload(self, start_response, name, tok=None):
        cfg = self.env["cfg"]
        static_root = os.environ.get("UPLOAD_STATIC_DIR") or os.path.join(_ROOT, "static", "apps")
        try:
            out = upmod.commit(name, self.env["gh"], cfg.repo_owner, cfg.repo_name,
                               cfg.get("repo.ref", "main"), static_root,
                               store=self.env.get("store"))
        except upmod.UploadCommitError as exc:
            log.error("upload commit فشل: %s", str(exc)[:300])
            return self._json(start_response, "502 Bad Gateway",
                              {"ok": False, "error": str(exc)[:300],
                               "github_status": exc.status,
                               "github_body": (exc.body or "")[:800],
                               "parts_done": exc.parts_done,
                               "parts_total": exc.parts_total,
                               "kept_parts": True}, UPLOAD_CORS)
        except Exception as exc:  # noqa: BLE001
            log.exception("upload commit فشل")
            return self._json(start_response, "502 Bad Gateway",
                              {"ok": False, "error": str(exc)[:300]}, UPLOAD_CORS)
        if not out:
            return self._json(start_response, "404 Not Found",
                              {"ok": False, "error": "مفيش ملف مرفوع بالاسم ده"},
                              UPLOAD_CORS)
        rel, size, sha, parts = out
        if tok:
            try:
                tokmod.burn(self.env["store"], tok)
                log.info("upload: التوكن اتحرق بعد الرفع")
            except Exception:  # noqa: BLE001
                log.exception("حرق توكن الرفع فشل")
        log.info("upload: خلص %s (%d بايت، %d أجزاء)", name, size, len(parts))
        return self._json(start_response, "200 OK",
                          {"ok": True, "url": PUBLIC_BASE + rel, "bytes": size,
                           "sha256": sha, "parts": parts}, UPLOAD_CORS)

    # ------------------------------------------------------------- routes
    def _unauthorized(self, start_response):
        start_response("401 Unauthorized",
                       [("Content-Type", "text/plain; charset=utf-8"),
                        ("WWW-Authenticate", 'Basic realm="montage"')])
        return [b"auth required"]

    def _dl_body(self, environ):
        raw = self._body(environ) or b"{}"
        try:
            return json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            return {}

    def post_dl_probe(self, environ, start_response):
        data = self._dl_body(environ)
        url = (data.get("url") or "").strip()
        if not dlmod.is_youtube(url):
            return self._json(start_response, "400 Bad Request",
                              {"error": "اللينك مش لينك يوتيوب"})
        try:
            return self._json(start_response, "200 OK", dlmod.probe(url))
        except Exception as exc:  # noqa: BLE001
            log.warning("probe فشل: %s", str(exc)[:200])
            return self._json(start_response, "502 Bad Gateway",
                              {"error": dlmod._explain(exc)})

    def post_dl_start(self, environ, start_response):
        data = self._dl_body(environ)
        url = (data.get("url") or "").strip()
        quality = (data.get("quality") or "1080").strip()
        try:
            job = dlmod.start(url, quality)
        except ValueError as exc:
            return self._json(start_response, "400 Bad Request", {"error": str(exc)})
        return self._json(start_response, "200 OK", {"id": job.id, "status": job.status})

    def get_dl_status(self, environ, start_response):
        qs = urllib.parse.parse_qs(environ.get("QUERY_STRING") or "")
        jid = (qs.get("id") or [""])[0]
        job = dlmod.JOBS.get(jid)
        if not job:
            return self._json(start_response, "404 Not Found", {"error": "مفيش تنزيل بالرقم ده"})
        return self._json(start_response, "200 OK", job.as_dict())

    def get_static_apk(self, environ, start_response):
        """يخدم ملف ثابت (Nazzel APK) من static/ بنفس دعم Range بتاع /dl/file."""
        apk = os.path.join(_ROOT, "static", "nazzel.apk")
        if not os.path.exists(apk):
            return self._json(start_response, "404 Not Found", {"error": "not found"})
        size = os.path.getsize(apk)
        start, end = 0, size - 1
        status = "200 OK"
        m = re.match(r"bytes=(\d*)-(\d*)", environ.get("HTTP_RANGE") or "")
        if m:
            if m.group(1):
                start = int(m.group(1))
            if m.group(2):
                end = min(int(m.group(2)), size - 1)
            if start > end or start >= size:
                start_response("416 Range Not Satisfiable",
                               [("Content-Range", "bytes */%d" % size)])
                return [b""]
            status = "206 Partial Content"
        length = end - start + 1
        headers = [("Content-Type", "application/vnd.android.package-archive"),
                   ("Content-Length", str(length)),
                   ("Accept-Ranges", "bytes"),
                   ("Content-Disposition",
                    'attachment; filename="Nazzel-2.0.0-alpha.8-arm64.apk"'),
                   ("Cache-Control", "no-store")]
        if status == "206 Partial Content":
            headers.append(("Content-Range", "bytes %d-%d/%d" % (start, end, size)))
        start_response(status, headers)
        f = open(apk, "rb")
        f.seek(start)

        def stream():
            remaining = length
            try:
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk
            finally:
                f.close()
        return stream()

    def get_dl_file(self, environ, start_response):
        qs = urllib.parse.parse_qs(environ.get("QUERY_STRING") or "")
        jid = (qs.get("id") or [""])[0]
        job = dlmod.JOBS.get(jid)
        if not job or job.status != "ready" or not job.path or not os.path.exists(job.path):
            return self._json(start_response, "404 Not Found", {"error": "الملف مش جاهز"})
        size = os.path.getsize(job.path)
        start, end = 0, size - 1
        status = "200 OK"
        m = re.match(r"bytes=(\d*)-(\d*)", environ.get("HTTP_RANGE") or "")
        if m:
            if m.group(1):
                start = int(m.group(1))
            if m.group(2):
                end = min(int(m.group(2)), size - 1)
            if start > end or start >= size:
                start_response("416 Range Not Satisfiable",
                               [("Content-Range", "bytes */%d" % size)])
                return [b""]
            status = "206 Partial Content"
        length = end - start + 1
        headers = [("Content-Type", "application/octet-stream"),
                   ("Content-Length", str(length)),
                   ("Accept-Ranges", "bytes"),
                   ("Content-Disposition", 'attachment; filename="%s"' % job.filename),
                   ("Cache-Control", "no-store")]
        if status == "206 Partial Content":
            headers.append(("Content-Range", "bytes %d-%d/%d" % (start, end, size)))
        start_response(status, headers)
        f = open(job.path, "rb")
        f.seek(start)

        def stream():
            remaining = length
            try:
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk
            finally:
                f.close()
        return stream()

    CORS_MEDIA_HEADERS = [("Access-Control-Allow-Origin", "*"),
                          ("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS"),
                          ("Access-Control-Expose-Headers",
                           "Content-Length, Content-Range, Accept-Ranges")]

    def _hydrate_from_repo(self, name):
        """القرص مؤقت: لو الملف اتمسح بعد restart بنجيبه من الريبو ونخزنه محليًا."""
        if not name.startswith("apps/"):
            return False
        cfg = self.env["cfg"]
        if not (cfg.repo_owner and cfg.repo_name):
            return False
        ref = cfg.get("repo.ref", "main")
        root = os.path.join(_ROOT, "static")
        full = os.path.normpath(os.path.join(root, name))
        if not full.startswith(root + os.sep):
            return False
        os.makedirs(os.path.dirname(full), exist_ok=True)
        got = False
        for i in range(60):
            p = "%s.part-%02d" % (full, i)
            if os.path.exists(p):
                continue
            try:
                data = self.env["gh"].get_file_bytes(cfg.repo_owner, cfg.repo_name,
                                                     "static/" + name + ".part-%02d" % i, ref)
            except Exception:  # noqa: BLE001
                log.exception("جلب الجزء %d من الريبو فشل", i)
                break
            if data is None:
                break
            with open(p, "wb") as f:
                f.write(data)
            got = True
        if got:
            log.info("hydrated %s من الريبو", name)
        return got

    def get_static(self, environ, start_response, path, head=False, options=False):
        """ملفات ثابتة من فولدر static (زي ملفات الفيديو اللي بنشاركها بلينك)."""
        name = (path or "").lstrip("/")
        if not name or name.startswith(".") or ".." in name.split("/"):
            return None
        if name.count("/") > 3:
            return None
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "static")
        full = os.path.normpath(os.path.join(root, name))
        if not full.startswith(root + os.sep):
            return None
        chunks = []
        if not os.path.isfile(full):
            import glob
            chunks = sorted(glob.glob(full + ".part-*"))
            if not chunks and self._hydrate_from_repo(name):
                chunks = sorted(glob.glob(full + ".part-*"))
            if not chunks:
                return None
        else:
            chunks = [full]
        sizes = [os.path.getsize(c) for c in chunks]
        total = sum(sizes)
        if options:
            start_response("204 No Content", self.CORS_MEDIA_HEADERS +
                           [("Access-Control-Max-Age", "600")])
            return [b""]
        size = total
        ctype = "application/octet-stream"
        if name.endswith(".mp4"):
            ctype = "video/mp4"
        elif name.endswith(".json"):
            ctype = "application/json; charset=utf-8"
        elif name.endswith(".apk"):
            ctype = "application/vnd.android.package-archive"
        elif name.endswith((".jpg", ".jpeg")):
            ctype = "image/jpeg"
        elif name.endswith(".txt"):
            ctype = "text/plain; charset=utf-8"
        start, end = 0, size - 1
        status = "200 OK"
        m = re.match(r"bytes=(\d*)-(\d*)", environ.get("HTTP_RANGE") or "")
        if m:
            if m.group(1):
                start = int(m.group(1))
            if m.group(2):
                end = min(int(m.group(2)), size - 1)
            if start > end or start >= size:
                start_response("416 Range Not Satisfiable",
                               [("Content-Range", "bytes */%d" % size)])
                return [b""]
            status = "206 Partial Content"
        length = end - start + 1
        headers = [("Content-Type", ctype), ("Content-Length", str(length)),
                   ("Accept-Ranges", "bytes"), ("Cache-Control", "public, max-age=300")]
        headers.extend(self.CORS_MEDIA_HEADERS)
        if status == "206 Partial Content":
            headers.append(("Content-Range", "bytes %d-%d/%d" % (start, end, size)))
        start_response(status, headers)
        if head:
            return [b""]
        def stream():
            remaining = length
            pos = start
            for path, csize in zip(chunks, sizes):
                if remaining <= 0:
                    break
                if pos >= csize:
                    pos -= csize
                    continue
                with open(path, "rb") as f:
                    f.seek(pos)
                    take = min(remaining, csize - pos)
                    while take > 0:
                        block = f.read(min(65536, take))
                        if not block:
                            break
                        take -= len(block)
                        remaining -= len(block)
                        yield block
                pos = 0
        return stream()

    def get_verify(self, environ, start_response):
        qs = urllib.parse.parse_qs(environ.get("QUERY_STRING") or "")
        mode = (qs.get("hub.mode") or [""])[0]
        token = (qs.get("hub.verify_token") or [""])[0]
        challenge = (qs.get("hub.challenge") or [""])[0]
        expected = self.env["secrets"].get("wa_verify_token") or ""
        if mode == "subscribe" and expected and hmac.compare_digest(token, expected):
            log.info("تحقق الويبهوك نجح")
            return self._text(start_response, "200 OK", challenge)
        log.warning("تحقق الويبهوك فشل (mode=%s)", mode)
        return self._text(start_response, "403 Forbidden", "forbidden")

    def post_webhook(self, environ, start_response):
        if not self.env["design"]:
            return self._json(start_response, "503 Service Unavailable",
                              {"error": "design lock", "detail": self.env["design_error"]})
        raw = self._body(environ)
        if raw is None:
            return self._json(start_response, "413 Payload Too Large", {"error": "too large"})
        sig = environ.get("HTTP_X_HUB_SIGNATURE_256", "")
        secret = self.env["secrets"].get("wa_app_secret") or ""
        if not self.verify_signature(secret, raw, sig):
            log.warning("توقيع واتساب غلط — الطلب اترفض")
            return self._json(start_response, "403 Forbidden", {"error": "bad signature"})
        try:
            payload = json.loads(raw.decode("utf-8"))
        except ValueError:
            return self._json(start_response, "400 Bad Request", {"error": "bad json"})
        # المعالجة هنا مباشرة: الشغل التقيل كله على Actions، فالرد بياخد ثانية أو اتنين
        # (الطابور في الخلفية كان بيقف تحت gunicorn، فاتشال)
        try:
            with self._lock:
                self.env["bot"].handle_webhook(payload)
        except Exception:
            log.exception("معالجة الويب هوك فشلت")
        return self._text(start_response, "200 OK", "EVENT_RECEIVED")

    def post_callback(self, environ, start_response):
        raw = self._body(environ)
        if raw is None:
            return self._json(start_response, "413 Payload Too Large", {"error": "too large"})
        ok, why = self.verify_callback(
            self.env["secrets"].get("callback_secret") or "", raw,
            environ.get("HTTP_X_CALLBACK_SIGNATURE", ""),
            environ.get("HTTP_X_CALLBACK_TIMESTAMP", ""))
        if not ok:
            log.warning("كولباك مرفوض (%s)", why)
            return self._json(start_response, "403 Forbidden", {"error": "bad signature", "why": why})
        try:
            payload = json.loads(raw.decode("utf-8"))
        except ValueError:
            return self._json(start_response, "400 Bad Request", {"error": "bad json"})
        result, status = self.env["bot"].on_callback(payload)
        code = "200 OK" if status == 200 else ("404 Not Found" if status == 404
                                               else "400 Bad Request")
        return self._json(start_response, code, {"result": result})

    def reconfigure_tg(self, token):
        """بعد ما التوكن يتسجل من صفحة التفعيل: نشغل جومانا بيه على طول."""
        from tg.service import TgService
        old = self.env.get("tg")
        try:
            if old is not None:
                old.stop()
        except Exception:  # noqa: BLE001
            log.exception("إيقاف النسخة القديمة فشل")
        svc = TgService(token=token, store=self.env.get("tg_store"),
                        webhook_secret=self.env.get("tg_webhook_secret") or "",
                        webhook_url=self.env.get("tg_public_url") or "",
                        owner_id=os.environ.get("TG_OWNER_ID") or "0",
                        owner_name=(os.environ.get("TG_OWNER_NAME") or "أحمد"))
        svc.start()
        self.env["tg"] = svc
        log.info("جومانا اتعاد تشغيلها بالتوكن الجديد: @%s", svc.me.get("username"))

    def tg_aikey_ui(self, environ, start_response):
        """صفحة صغيرة بتاخد المفتاح من الـfragment (مش بيتبعت للسيرفر في اللوج) وتبعته."""
        html = ("<!doctype html><meta charset=utf-8><title>key</title>"
                "<body style=\"font:16px system-ui;padding:24px\">جاري التركيب…"
                "<script>(function(){var h=new URLSearchParams(location.hash.slice(1));"
                "var key=h.get('key')||'',setup=h.get('setup')||'';"
                "history.replaceState(null,'','/tg/aikey-ui');"
                "if(!key||!setup){document.body.textContent='missing';return;}"
                "fetch('/tg/aikey/'+encodeURIComponent(setup),{method:'POST',"
                "headers:{'Content-Type':'application/json'},body:JSON.stringify({key:key})})"
                ".then(function(r){return r.text()}).then(function(t){"
                "document.body.textContent='RESULT '+t.slice(0,300)})"
                ".catch(function(e){document.body.textContent='ERR '+e});})();</script>")
        payload = html.encode("utf-8")
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8"),
                                  ("Content-Length", str(len(payload))),
                                  ("Cache-Control", "no-store")])
        return [payload]

    def tg_aikey(self, environ, start_response, path, method):
        """تركيب مفتاح Groq مرة واحدة بمفتاح الإعداد، بعد فحصه مع Groq نفسه."""
        svc = self.env.get("tg")
        want = (os.environ.get("TG_SETUP_KEY") or "").strip()
        key = path[len("/tg/aikey/"):].strip("/")
        if not svc or not want or key != want:
            return self._json(start_response, "404 Not Found", {"error": "not found"})
        if method != "POST":
            return self._json(start_response, "405 Method Not Allowed", {"error": "method"})
        raw = self._body(environ) or b""
        text_body = raw.decode("utf-8", "replace")
        value = ""
        try:
            value = (json.loads(text_body) or {}).get("key") or ""
        except ValueError:
            try:
                fields = urllib.parse.parse_qs(text_body, keep_blank_values=True)
                value = (fields.get("key") or [""])[0]
            except Exception:  # noqa: BLE001
                value = ""
        if not value:
            return self._json(start_response, "400 Bad Request", {"error": "bad body"})
        from tg.ai import check_groq_key
        from tg.setup import save_ai_key
        ok, note = check_groq_key(value)
        if not ok:
            return self._json(start_response, "400 Bad Request", {"ok": False, "note": note})
        try:
            save_ai_key(self.env.get("tg_store"), value)
        except Exception:  # noqa: BLE001
            log.exception("تخزين مفتاح Groq فشل")
            return self._json(start_response, "500 Internal Server Error", {"ok": False})
        svc.ai.groq_key = value.strip()
        svc.ai.last_error = ""
        log.info("مفتاح Groq اتركّب: %s", note)
        return self._json(start_response, "200 OK", {"ok": True, "note": note,
                                                     "ai": svc.ai.health()})

    def tg_recent(self, environ, start_response, path):
        """آخر الردود اللي جومانا بعتها — للمراجعة بس، بمفتاح الإعداد."""
        svc = self.env.get("tg")
        want = (os.environ.get("TG_SETUP_KEY") or "").strip()
        key = path[len("/tg/recent/"):].strip("/")
        if not svc or not want or key != want:
            return self._json(start_response, "404 Not Found", {"error": "not found"})
        sent = list(getattr(svc.api, "sent", []))[-15:]
        return self._json(start_response, "200 OK", {"count": len(sent), "sent": sent})

    def tg_setup(self, environ, start_response, path, method):
        """صفحة تسليم التوكن مرة واحدة — مفيش تسجيل لقيمة التوكن في أي لوج."""
        setup = self.env.get("tg_setup")
        if setup is None:
            return self._text(start_response, "404 Not Found", "not found")
        key = path[len("/tg/setup/"):].strip("/")
        proto = (environ.get("HTTP_X_FORWARDED_PROTO") or environ.get("wsgi.url_scheme") or "")
        https = proto.lower() == "https"
        if method == "GET":
            code, body = setup.get(key, https=https)
        elif method == "POST":
            code, body = setup.post(key, self._body(environ) or b"", https=https)
        else:
            return self._json(start_response, "405 Method Not Allowed", {"error": "method"})
        payload = body.encode("utf-8")
        start_response("%d %s" % (code, "OK" if code == 200 else "Error"),
                       [("Content-Type", "text/html; charset=utf-8"),
                        ("Content-Length", str(len(payload))),
                        ("Cache-Control", "no-store"),
                        ("Referrer-Policy", "no-referrer"),
                        ("X-Frame-Options", "DENY"),
                        ("X-Robots-Tag", "noindex")])
        return [payload]

    def post_tg(self, environ, start_response):
        """ويبهوك تيليجرام (جومانا). بيتحقق من الهيدر السري اللي تيليجرام بيبعته."""
        svc = self.env.get("tg")
        if not svc:
            return self._json(start_response, "503 Service Unavailable",
                              {"error": "telegram not configured"})
        if not svc.check_secret(environ.get("HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN", "")):
            log.warning("تحديث تيليجرام ات رفض: السر غلط")
            return self._json(start_response, "403 Forbidden", {"error": "bad secret"})
        raw = self._body(environ)
        if raw is None:
            return self._json(start_response, "413 Payload Too Large", {"error": "too large"})
        try:
            payload = json.loads(raw.decode("utf-8"))
        except ValueError:
            return self._json(start_response, "400 Bad Request", {"error": "bad json"})
        try:
            svc.handle_update(payload)
        except Exception:
            log.exception("معالجة تحديث تيليجرام فشلت")
        return self._text(start_response, "200 OK", "ok")

    def _github_check(self):
        cfg = self.env["cfg"]
        sec = self.env["secrets"]
        out = {"token_len": len(sec.get("github_token") or ""),
               "repo": cfg.get("repo.slug") or None}
        if not (cfg.repo_owner and cfg.repo_name and sec.get("github_token")):
            out["status"] = "not_configured"
            return out
        try:
            self.env["gh"].request("GET", "/repos/%s/%s" % (cfg.repo_owner, cfg.repo_name))
            out["status"] = "ok"
        except Exception as exc:
            out["status"] = "error"
            out["error"] = str(exc)[:200]
        return out

    def get_health(self, environ, start_response):
        design = self.env.get("design")
        tg = self.env.get("tg")
        return self._json(start_response, "200 OK", {
            "ok": True,
            "version": VERSION,
            "design_lock": "ok" if design else "broken",
            "design_fingerprint": design.fingerprint if design else None,
            "design_error": self.env.get("design_error"),
            "queue": self.q.qsize(),
            "store": type(self.env["store"]).__name__,
            "repo": self.env["cfg"].get("repo.slug") or None,
            "allowed_senders": len(self.env["cfg"].get("whatsapp.allowed_senders", [])),
            "github": self._github_check(),
            "telegram": tg.health() if tg else {"ready": False},
            "commit": (os.environ.get("RENDER_GIT_COMMIT") or "")[:7],
            "time": int(time.time()),
        })


def build_env(root=None, secrets=None, store=None, gh=None, wa=None, design=None):
    """يبني كل التبعيات. أي حاجة مش متظبطة بتفشل بهدوء وبتظهر في /health."""
    root = root or configmod.ROOT
    cfg = configmod.Config.load(root=root)
    sec = dict(cfg.secrets)
    if secrets:
        sec.update(secrets)

    design_error = None
    if design is None:
        try:
            design = designmod.load(root)
        except designmod.DesignLockError as exc:
            design_error = str(exc)
            log.error("قفل التصميم مكسور: %s", design_error)

    wa = wa or WhatsApp(token=sec.get("wa_token", ""),
                        phone_number_id=sec.get("wa_phone_number_id", ""),
                        api_base=cfg.get("whatsapp.api_base"),
                        version=cfg.get("whatsapp.graph_version"))
    gh = gh or GitHub(token=sec.get("github_token", ""))
    if store is None:
        if cfg.repo_owner and cfg.repo_name:
            store = GitHubStore(gh, cfg.repo_owner, cfg.repo_name,
                                cfg.get("repo.ref", "main"), cfg.get("repo.state_dir", "state"))
        else:
            log.warning("الريبو مش متظبط — هستخدم ملفات محلية (للتجربة بس)")
            store = FileStore(os.path.join(root, "var", "state"))
    bot = Bot(cfg, wa, store, gh, design) if design else None

    tg = None
    # حالة جومانا في فرع مستقل: كل حفظ = commit، ومش عايزين كل حفظ
    # يشغّل نشر جديد على Render (النشر بيتابع main بس).
    tg_store = store
    if cfg.repo_owner and cfg.repo_name and sec.get("github_token"):
        tg_store = GitHubStore(gh, cfg.repo_owner, cfg.repo_name,
                               os.environ.get("TG_STATE_REF", "tg-state"), "state")

    # الأولوية للتوكن اللي اتسجل من صفحة التفعيل (ده الأحدث)، وبعدين متغير البيئة.
    token = ""
    try:
        from tg.setup import load_token
        token = load_token(tg_store)
    except Exception:  # noqa: BLE001
        token = ""
    if not token:
        token = (os.environ.get("TG_BOT_TOKEN") or "").strip()
    ai_key = ""
    try:
        from tg.setup import load_ai_key
        ai_key = load_ai_key(tg_store)
    except Exception:  # noqa: BLE001
        ai_key = ""
    if token:
        try:
            from tg.service import TgService
            tg = TgService(token=token, store=tg_store,
                           webhook_secret=(os.environ.get("TG_WEBHOOK_SECRET") or "").strip(),
                           webhook_url=(os.environ.get("TG_PUBLIC_URL") or "").strip(),
                           owner_id=(os.environ.get("TG_OWNER_ID") or "0").strip(),
                           owner_name=(os.environ.get("TG_OWNER_NAME") or "أحمد").strip(),
                           groq_key=ai_key)
            tg.start()
            log.info("جومانا شغالة: @%s", tg.me.get("username"))
        except Exception:
            log.exception("جومانا مش اشتغلت")
            tg = None

    tg_setup = None
    try:
        from tg import setup as setupmod
        setup_key = (os.environ.get("TG_SETUP_KEY") or "").strip()
        if setup_key:
            tg_setup = setupmod.Setup(
                key=setup_key,
                until=int(os.environ.get("TG_SETUP_UNTIL") or 0),
                store=tg_store,
                get_me=setupmod.telegram_get_me())
    except Exception:  # noqa: BLE001
        log.exception("صفحة تفعيل التوكن مش جاهزة")
        tg_setup = None

    return {
        "cfg": cfg,
        "secrets": sec,
        "store": store,
        "gh": gh,
        "wa": wa,
        "design": design,
        "design_error": design_error,
        "bot": bot,
        "tg": tg,
        "tg_store": tg_store,
        "tg_setup": tg_setup,
        "tg_webhook_secret": (os.environ.get("TG_WEBHOOK_SECRET") or "").strip(),
        "tg_public_url": (os.environ.get("TG_PUBLIC_URL") or "").strip(),
    }


def build_app(root=None, **kw):
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    return App(build_env(root=root, **kw))
