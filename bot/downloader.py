"""تنزيل فيديو يوتيوب لمكتبة الموبايل.

الشغل بيتم على السيرفر: yt-dlp بينزّل أعلى جودة mp4 متوافقة (h264/aac) لحد 1080p،
والملف بيتخدم للموبايل كتحميل مباشر (Content-Disposition) من غير أي تسجيل دخول.
مفيش أي رفع على الدرايف هنا — الدرايف اختياري ومقفول افتراضيًا.
"""
import os
import re
import shutil
import threading
import time
import uuid

log_events = []

QUALITIES = {
    "1080": ("1080p", "bv*[height<=1080][vcodec^=avc1]+ba[acodec^=mp4a]/"
                      "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/"
                      "b[height<=1080]"),
    "720": ("720p", "bv*[height<=720][vcodec^=avc1]+ba[acodec^=mp4a]/"
                    "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/"
                    "b[height<=720]"),
    "audio": ("صوت m4a", "ba[ext=m4a]/ba"),
}

# عملاء يوتيوب اللي بنجربهم بالترتيب (سيرفرات الاستضافة بتتحظر بعضهم)
CLIENTS = [None, ["tv"], ["android_vr"], ["web_embedded"], ["ios"], ["mweb"]]
WORKING_CLIENT = None
PROBE_BUDGET_S = 35.0

URL_RE = re.compile(r"^https?://([a-z0-9-]+\.)*(youtube\.com|youtu\.be|m\.youtube\.com)/", re.I)


def is_youtube(url):
    return bool(URL_RE.match((url or "").strip()))


def _ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _ydl(extra=None):
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True,
            "socket_timeout": 30, "retries": 3, "noprogress": True}
    ff = _ffmpeg()
    if ff:
        opts["ffmpeg_location"] = ff
    opts.update(extra or {})
    return yt_dlp.YoutubeDL(opts)


def _client_args(client):
    return {"extractor_args": {"youtube": {"player_client": client}}} if client else {}


def _order():
    clients = list(CLIENTS)
    if WORKING_CLIENT in clients:
        clients.remove(WORKING_CLIENT)
        clients.insert(0, WORKING_CLIENT)
    return clients


def probe(url):
    """بيانات الفيديو + تقدير حجم كل جودة قبل التنزيل."""
    global WORKING_CLIENT
    info = None
    last = None
    started = time.time()
    for client in _order():
        if time.time() - started > PROBE_BUDGET_S:
            break
        try:
            info = _ydl(dict(_client_args(client), skip_download=True)).extract_info(
                url, download=False)
            WORKING_CLIENT = client
            break
        except Exception as exc:  # noqa: BLE001
            last = exc
            log_events.append("probe فشل (%s): %s" % (client, str(exc)[:160]))
    if info is None:
        raise last or RuntimeError("مش قادر أقرأ الفيديو")
    formats = info.get("formats") or []
    return {"title": info.get("title") or "", "duration": info.get("duration") or 0,
            "uploader": info.get("uploader") or "",
            "sizes": {k: _estimate(formats, k) for k in QUALITIES}}


def _estimate(formats, quality):
    def best(pred):
        cands = [f for f in formats if pred(f)]
        return max(cands, key=lambda f: (f.get("height") or 0, f.get("tbr") or 0)) if cands else None

    def size(f):
        return int(f.get("filesize") or f.get("filesize_approx") or 0)

    def is_video(f):
        return f.get("vcodec") not in (None, "none")

    def is_audio(f):
        return f.get("acodec") not in (None, "none") and f.get("vcodec") == "none"

    if quality == "audio":
        a = best(is_audio)
        return size(a) if a else 0
    limit = int(quality)
    v = best(lambda f: is_video(f) and f.get("acodec") == "none" and f.get("ext") == "mp4"
             and (f.get("height") or 0) <= limit)
    if not v:
        v = best(lambda f: is_video(f) and f.get("acodec") == "none"
                 and (f.get("height") or 0) <= limit)
    a = best(is_audio)
    progressive = best(lambda f: is_video(f) and f.get("acodec") not in (None, "none")
                       and (f.get("height") or 0) <= limit)
    total = (size(v) + size(a)) if v else 0
    if not total and progressive:
        total = size(progressive)
    return total


def safe_name(title, ext="mp4"):
    name = re.sub(r"[^\w\u0600-\u06FF\- ]+", "_", (title or "video")).strip()[:80]
    return "%s.%s" % (name or "video", ext)


class Job:
    def __init__(self, url, quality, workdir):
        self.id = uuid.uuid4().hex[:12]
        self.url = url
        self.quality = quality if quality in QUALITIES else "1080"
        self.workdir = workdir
        self.status = "queued"
        self.progress = 0.0
        self.path = None
        self.filename = None
        self.title = ""
        self.error = None
        self.bytes = 0
        self.created = time.time()
        self._lock = threading.Lock()

    def as_dict(self):
        with self._lock:
            return {"id": self.id, "status": self.status, "progress": round(self.progress, 3),
                    "title": self.title, "filename": self.filename, "bytes": self.bytes,
                    "error": self.error, "quality": self.quality}


JOBS = {}
JOBS_LOCK = threading.Lock()
MAX_BYTES = int(os.environ.get("DL_MAX_BYTES", str(1024 ** 3)))


def workdir_root():
    return os.environ.get("DL_WORKDIR", "/tmp/downloader")


def start(url, quality):
    if not is_youtube(url):
        raise ValueError("اللينك مش لينك يوتيوب")
    root = workdir_root()
    os.makedirs(root, exist_ok=True)
    job = Job(url.strip(), quality, os.path.join(root, uuid.uuid4().hex[:8]))
    os.makedirs(job.workdir, exist_ok=True)
    with JOBS_LOCK:
        JOBS[job.id] = job
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    return job


def _hook(job):
    def hook(d):
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            got = d.get("downloaded_bytes") or 0
            if total:
                job.progress = min(0.99, got / total)
        elif d.get("status") == "finished":
            job.progress = 0.99
    return hook


def _run(job):
    ext = "m4a" if job.quality == "audio" else "mp4"
    tmpl = os.path.join(job.workdir, "src.%(ext)s")
    last = None
    info = None
    ydl = None
    try:
        job.status = "running"
        global WORKING_CLIENT
        for client in _order():
            extra = _client_args(client)
            try:
                ydl = _ydl(dict(extra, format=QUALITIES[job.quality][1], outtmpl=tmpl,
                                merge_output_format=ext, progress_hooks=[_hook(job)]))
                info = ydl.extract_info(job.url, download=True)
                WORKING_CLIENT = client
                break
            except Exception as exc:  # noqa: BLE001
                last = exc
                log_events.append("محاولة تنزيل فشلت (%s): %s" % (client, str(exc)[:160]))
        if info is None:
            raise last or RuntimeError("التنزيل فشل")
        job.title = info.get("title") or ""
        src = ydl.prepare_filename(info)
        if not os.path.exists(src):
            found = [os.path.join(job.workdir, f) for f in os.listdir(job.workdir)
                     if not f.endswith((".part", ".ytdl"))]
            if not found:
                raise RuntimeError("الملف مش موجود بعد التنزيل")
            src = found[0]
        final = os.path.join(job.workdir, safe_name(job.title, ext))
        shutil.move(src, final)
        size = os.path.getsize(final)
        if size > MAX_BYTES:
            os.remove(final)
            raise RuntimeError("الملف أكبر من الحد (%d ميجا)" % (MAX_BYTES // (1024 * 1024)))
        with job._lock:
            job.path = final
            job.filename = os.path.basename(final)
            job.bytes = size
            job.status = "ready"
            job.progress = 1.0
    except Exception as exc:  # noqa: BLE001
        with job._lock:
            job.status = "failed"
            job.error = _explain(exc)
        log_events.append("فشل: %s" % str(exc)[:300])


def _explain(exc):
    text = str(exc)
    if ("Failed to extract any player response" in text
            or "Sign in to confirm" in text or "not a bot" in text):
        return ("يوتيوب رفض التنزيل من سيرفر الاستضافة (بيشك إنه بوت). جرّب تاني، "
                "ولو فضل رافض محتاج نغيّر طريقة الاتصال.")
    if "Video unavailable" in text or "Private video" in text:
        return "الفيديو مش متاح (خاص أو محذوف)."
    if "age" in text.lower() and "confirm" in text.lower():
        return "الفيديو محتاج تأكيد سن."
    return "التنزيل فشل: %s" % text[:200]


def cleanup(max_age_s=3600):
    now = time.time()
    with JOBS_LOCK:
        for jid, job in list(JOBS.items()):
            if now - job.created > max_age_s:
                shutil.rmtree(job.workdir, ignore_errors=True)
                JOBS.pop(jid, None)
