"""منطق البوت: يستقبل فيديو + كابشنات، يعمل جوب، ويرد بالحالة.

قواعد ثابتة:
- بيرد على رقم واحد بس (allowed_senders). أي رقم تاني بيتجاهله تمامًا.
- مفيش أي حاجة في الرسالة تقدر تغيّر التصميم. الرسايل بتتقرا كمدخلات بس:
  فيديو، ملف كابشنات، وأوامر نصية للاستعلام (مساعدة / الحالة).
- مفيش نشر في أي مكان: كل الردود رايحة لأحمد بس.
"""
import copy
import hashlib
import json
import logging
import os
import re
import secrets
import time

from . import captions as capmod

log = logging.getLogger("bot")

ACTIVE = ("queued", "dispatched", "rendering")

MENU = [{"id": "go", "title": "شغّل"},
        {"id": "status", "title": "الحالة"},
        {"id": "settings", "title": "إعدادات"}]

SETTINGS_ROWS = [
    {"id": "band", "title": "مكان الشريط",
     "description": "عايز الفيديو يبدأ من فوق ولا من تحت"},
    {"id": "nasheed", "title": "النشيد",
     "description": "تشغيل أو إيقاف النشيد تحت الصوت"},
    {"id": "clip", "title": "بداية ونهاية المقطع",
     "description": "حدد مقطع من الفيديو"},
    {"id": "preview", "title": "معاينة التصميم",
     "description": "شوف شكل التصميم المقفول"},
    {"id": "delete", "title": "احذف البوت",
     "description": "مسح كل حاجة وإيقاف البوت"},
]

DESIGN_PARAMS = {
    "band.source_y_ratio": {"label": "مكان الشريط", "type": float, "min": 0.0, "max": 0.6,
                            "hint": "رقم من 0 لـ 0.6 (0.29 = الحالي)"},
    "band.height": {"label": "ارتفاع الشريط", "type": int, "min": 300, "max": 900,
                    "hint": "رقم من 300 لـ 900 (664 = الحالي)"},
    "caption.size": {"label": "حجم خط الكابشن", "type": int, "min": 44, "max": 140,
                     "hint": "رقم من 44 لـ 140 (98 = الحالي)"},
    "audio.bed_under_voice_db": {"label": "مستوى النشيد", "type": float, "min": 0.0,
                                 "max": 40.0, "hint": "7.3 = النشيد الحالي، 40 = مقفول"},
    "name.text": {"label": "الاسم", "type": str, "min": None, "max": None,
                  "hint": "نص قصير"},
}
FINAL = ("done", "failed")

REASONS = {
    "source_download_failed": "مش قادر أنزّل الفيديو من واتساب (اللينك انتهت صلاحيته).",
    "source_too_big": "الفيديو أكبر من الحد المسموح.",
    "not_a_video": "الملف اللي وصل مش فيديو صالح.",
    "too_long": "الفيديو أطول من الحد المسموح للبوت.",
    "captions_missing": "ملف الكابشنات مش موجود مع الجوب.",
    "render_failed": "الرندر نفسه وقع في النص.",
    "master_check_failed": "الملف الناتج مش مطابق للمواصفات (1080×1920 / 30fps / h264).",
    "preview_failed": "مش قادر أطلع النسخة المضغوطة اللي واتساب يقبلها.",
    "drive_upload_failed": "مش قادر أرفع الماستر على الدرايف.",
    "design_lock_mismatch": "التصميم المقفول مش مطابق للبصمة، فالرندر اتوقف.",
    "timeout": "الرندر خد وقت أطول من المسموح.",
    "callback_failed": "الرندر خلص بس مش قادر أوصل النتيجة.",
    "canceled": "اتلغى بأمرك.",
}


# ------------------------------------------------------------------ قراءة النص
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_UNITS = {"ثانية": 1, "ثانيه": 1, "ثواني": 1, "ثانيتين": 2, "ثوان": 1,
          "دقيقة": 60, "دقيقه": 60, "دقائق": 60, "دقايق": 60, "دقيقتين": 120,
          "دقيقتان": 120, "ساعة": 3600, "ساعه": 3600, "ساعتين": 7200}


def drive_file_id(text):
    """يطلع id ملف درايف من اللينك، أو None. مش بيتعامل مع الفولدرات."""
    t = (text or "").translate(_AR_DIGITS)
    if "drive.google.com" not in t and "docs.google.com" not in t:
        return None
    if "/folders/" in t:
        return None
    m = re.search(r"/file/d/([A-Za-z0-9_-]{10,})", t) or \
        re.search(r"[?&]id=([A-Za-z0-9_-]{10,})", t)
    return m.group(1) if m else None


def _hms(token):
    parts = [int(p) for p in token.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def parse_clip(text):
    """يقرأ «من 1:13:45 لمدة دقيقة» أو «من الدقيقة 73 لمدة 30 ثانية»."""
    t = (text or "").translate(_AR_DIGITS)
    if "لمدة" not in t and "لمده" not in t:
        # صيغة تانية: «من 1:13:45 لـ 1:14:45»
        rng = re.search(
            r"من\s*(\d{1,2}:\d{2}(?::\d{2})?)\s*(?:لـ|ل\s|الى|إلى|لحد|حتى)\s*"
            r"(\d{1,2}:\d{2}(?::\d{2})?)", t)
        if not rng:
            return None
        start_s, end_s = _hms(rng.group(1)), _hms(rng.group(2))
        if end_s <= start_s:
            return None
        return {"start_s": float(start_s), "duration_s": float(end_s - start_s)}
    dur = None
    m = re.search(r"لمد[ةه]\s*(\d+(?:\.\d+)?)\s*([^\s\d]+)", t)
    if m:
        unit = _UNITS.get(m.group(2).strip(":.،,"))
        if unit:
            dur = float(m.group(1)) * unit
    if dur is None:
        m = re.search(r"لمد[ةه]\s*(دقيقتين|دقيقتان|ساعتين|نص دقيقة|نص ساعة|دقيقة|دقيقه|ساعة|ساعه)", t)
        if m:
            word = m.group(1)
            dur = {"نص دقيقة": 30, "نص ساعة": 1800}.get(word, _UNITS.get(word))
    if not dur:
        return None
    start = None
    m = re.search(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b", t)
    if m:
        start = _hms(m.group(1))
    else:
        m = re.search(r"الدقيق[ةه]\s*(\d+(?:\.\d+)?)", t)
        if m:
            start = float(m.group(1)) * 60
    if start is None:
        return None
    return {"start_s": round(float(start), 2), "duration_s": round(float(dur), 2)}


def clip_label(clip):
    def fmt_start(sec):
        sec = int(round(sec))
        h, rem = divmod(sec, 3600)
        mnt, sc = divmod(rem, 60)
        return ("%d:%02d:%02d" % (h, mnt, sc)) if h else ("%d:%02d" % (mnt, sc))

    def fmt_dur(sec):
        sec = int(round(sec))
        if sec < 60:
            return "%d ثانية" % sec
        if sec % 60 == 0 and sec < 3600:
            n = sec // 60
            return "دقيقة" if n == 1 else ("دقيقتين" if n == 2 else "%d دقيقة" % n)
        return fmt_start(sec)

    return fmt_start(clip["start_s"]), fmt_dur(clip["duration_s"])


def extract_json(text):
    """يحاول يطلع JSON من نص ملزوق، ولو حواليه كلام أو مسافات."""
    t = (text or "").strip()
    if not t:
        return None
    idx = [i for i in (t.find("["), t.find("{")) if i >= 0]
    if not idx:
        return None
    frag = t[min(idx):]
    cands = [frag]
    for closer in ("]", "}"):
        pos = frag.rfind(closer)
        if pos > 0:
            cands.append(frag[:pos + 1])
    for cand in cands:
        try:
            return json.loads(cand)
        except Exception:
            continue
    return None


def looks_like_captions(text):
    t = (text or "")
    return ('"words"' in t or ('"s"' in t and '"e"' in t))


def _nested(spec, path):
    cur = spec
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _set_nested(spec, path, value):
    parts = path.split(".")
    cur = spec
    for part in parts[:-1]:
        cur = cur.setdefault(part, {})
    cur[parts[-1]] = value
    return spec


class Bot:
    def __init__(self, cfg, wa, store, gh, design, seen=None, clock=None):
        self.cfg = cfg
        self.wa = wa
        self.store = store
        self.gh = gh
        self.design = design
        from .store import SeenLog
        self.seen = seen or SeenLog(store)
        self.clock = clock or time.time

    # ------------------------------------------------------------------ keys
    @staticmethod
    def pending_key(sender):
        return "pending/%s.json" % sender

    @staticmethod
    def job_key(job_id):
        return "jobs/%s.json" % job_id

    @staticmethod
    def control_key(name):
        return "control/%s.json" % name

    @staticmethod
    def index_key():
        return "control/jobs_index.json"

    @staticmethod
    def active_key(sender):
        return "active/%s.json" % sender

    # ------------------------------------------------------------------ إدخال
    def handle_webhook(self, payload):
        """يتنقل جوه payload واتساب ويوزّع الرسايل."""
        handled = 0
        for entry in payload.get("entry", []) or []:
            for change in entry.get("changes", []) or []:
                value = change.get("value") or {}
                if change.get("field") not in (None, "messages"):
                    continue
                meta = value.get("metadata") or {}
                for msg in value.get("messages", []) or []:
                    try:
                        self.handle_message(msg, meta)
                        handled += 1
                    except Exception:
                        log.exception("فشل في معالجة رسالة %s", msg.get("id"))
        return handled

    def handle_message(self, msg, meta):
        sender = str(msg.get("from") or "")
        msg_id = msg.get("id") or ""
        allowed = [str(x).lstrip("+") for x in self.cfg.get("whatsapp.allowed_senders", [])]
        if sender.lstrip("+") not in allowed:
            log.warning("رسالة من رقم مش مفعّل (%s) — اتجوهلت", sender[-4:] and "***" + sender[-3:])
            return "ignored"
        if self.cfg.get("whatsapp.ignore_group_messages", True) and msg.get("context", {}).get("group_id"):
            return "ignored"
        if not self.seen.check_and_add(msg_id):
            log.info("رسالة مكررة (%s) — اتجوهلت", msg_id)
            return "duplicate"
        if msg_id:
            self.wa.mark_read(msg_id)
        if self.store.get(self.control_key("deleted")):
            self._say(sender, self.cfg.text("deleted_again"))
            return "deleted"
        kind = msg.get("type")
        if kind == "video":
            return self.on_video(sender, msg)
        if kind == "document":
            return self.on_document(sender, msg)
        if kind == "text":
            return self.on_text(sender, msg)
        if kind == "interactive":
            return self.on_interactive(sender, msg)
        self._say(sender, self.cfg.text("unsupported"))
        return "unsupported"

    # ------------------------------------------------------------------ فيديو
    def on_video(self, sender, msg):
        video = msg.get("video") or {}
        media_id = video.get("id")
        if not media_id:
            self._say(sender, self.cfg.text("unsupported"))
            return "no_media"
        size = video.get("file_size") or 0
        if size and int(size) > int(self.cfg.get("job.max_source_bytes", 16777216)):
            self._say(sender, self.cfg.text("too_big"))
            return "too_big"
        pending = self.store.get(self.pending_key(sender)) or {}
        pending["video"] = {
            "media_id": media_id,
            "mime_type": video.get("mime_type") or "video/mp4",
            "file_size": int(size or 0),
            "message_id": msg.get("id"),
            "at": self.clock(),
        }
        return self._continue_or_ask(sender, pending, need="captions")

    # ------------------------------------------------------------------ كابشنات
    def on_document(self, sender, msg):
        """أي document بيتبعت بيتحاول يتقرأ JSON — .json أو .txt أو أي امتداد.

        واتساب بيرفض أحيانًا امتداد .json، فمش بنعتمد على الامتداد خالص.
        """
        doc = msg.get("document") or {}
        media_id = doc.get("id")
        filename = (doc.get("filename") or "").strip()
        mime = (doc.get("mime_type") or "").lower()
        if not media_id:
            self._say(sender, self.cfg.text("unsupported"))
            return "no_media"
        if mime.startswith(("video/", "audio/", "image/")):
            self._say(sender, self.cfg.text("unsupported"))
            return "not_captions"
        try:
            data, _mime = self.wa.download_media(media_id, max_bytes=4 * 1024 * 1024)
            obj = json.loads(data.decode("utf-8-sig"))
        except Exception as exc:
            log.warning("ملف الكابشنات مش مقروء (%s): %s", filename, exc)
            self._say(sender, self.cfg.text("captions_invalid",
                                            errors="- الملف مش JSON صالح (المحتوى لازم يكون ليستة [ ])."))
            return "bad_captions"
        return self._take_captions(sender, obj, filename or "caps.txt", msg.get("id"))

    def on_text(self, sender, msg):
        body = ((msg.get("text") or {}).get("body") or "").strip()
        low = body.lower()
        if self.store.get(self.control_key("deleted")):
            self._say(sender, self.cfg.text("deleted_again"))
            return "deleted"
        if self.store.get(self.control_key("design_proposal")) and "تأكيد" not in low:
            is_param = bool(re.match(r"[a-z_.]+\s*[=:]\s*.+$", body.strip()))
            if not is_param:
                self.store.delete(self.control_key("design_proposal"))
                self._say(sender, self.cfg.text("proposal_canceled"))
                return "proposal_canceled"
        # 1) كابشنات ملزوقة كنص
        log.info("نص وارد: len=%d head=%r", len(body), body[:40])
        if body[:1] in "[{" or looks_like_captions(body):
            obj = extract_json(body)
            if obj is None:
                self._say(sender, self.cfg.text("captions_truncated"))
                return "bad_captions_text"
            return self._take_captions(sender, obj, "caps-from-chat.json", msg.get("id"))
        # 2) لينك درايف للفيديو
        fid = drive_file_id(body)
        clip = parse_clip(body)
        if fid:
            pending = self.store.get(self.pending_key(sender)) or {}
            pending["video"] = {
                "drive_file_id": fid,
                "mime_type": "video/mp4",
                "file_size": 0,
                "source": "drive",
                "message_id": msg.get("id"),
                "at": self.clock(),
            }
            if clip:
                pending["clip"] = clip
            return self._continue_or_ask(sender, pending, need="captions",
                                         drive=True, clip=clip)
        # 3) أمر مقطع على فيديو مستني
        if clip:
            pending = self.store.get(self.pending_key(sender)) or {}
            if "video" not in pending:
                self._say(sender, self.cfg.text("clip_no_video"))
                return "clip_no_video"
            pending["clip"] = clip
            self.store.put(self.pending_key(sender), pending)
            start_l, dur_l = clip_label(clip)
            self._say(sender, self.cfg.text("clip_set", start=start_l, duration=dur_l))
            return "clip_set"
        # 4) أوامر التحكم
        def has(*words):
            return any(w in low for w in words)

        if "تأكيد" in low:
            return self.confirm_pending(sender)
        if has("احذف البوت", "امسح البوت", "شيل البوت", "حذف البوت"):
            self.store.put(self.control_key("delete_pending"), {"at": self.clock()})
            self._say(sender, self.cfg.text("delete_confirm"))
            return "delete_confirm"
        if has("رجّع التصميم", "ارجع التصميم", "رجوع التصميم"):
            return self.revert_design(sender)
        if has("غيّر التصميم", "غير التصميم", "عدل التصميم", "عدّل التصميم", "افتح التصميم"):
            self._say(sender, self.cfg.text("design_menu", table=self.design_table()))
            return "design_menu"
        if "=" in body or (":" in body and re.search(r"[a-z_.]+\s*:", body)):
            proposal = self.propose_design(body)
            if proposal:
                self._say(sender, self.cfg.text("confirm_change",
                                                path=DESIGN_PARAMS[proposal["path"]]["label"],
                                                old=proposal["old"], new=proposal["value"]))
                return "design_proposal"
        if has("النشيد", "نشيد"):
            return self.toggle_nasheed(sender)
        if has("مكان الشريط", "الشريط"):
            self._say(sender, self.cfg.text("ask_band"))
            return "ask_band"
        if has("الغي", "ألغي", "إلغاء", "الغاء", "كنسل", "cancel"):
            if self.cancel(sender):
                self._say(sender, self.cfg.text("canceled"))
            else:
                self._say(sender, self.cfg.text("nothing_to_cancel"))
            return "cancel"
        if has("امسح", "نضف", "نظف"):
            n = self.clear_old(sender)
            self._say(sender, self.cfg.text("cleared", count=n))
            return "clear"
        if low.strip(" .!") in ("وقف", "قف", "استوب", "stop"):
            self.set_stopped(True)
            self._say(sender, self.cfg.text("stopped"))
            return "stop"
        if low.strip(" .!") in ("التصميم", "design"):
            return self.send_design_frame(sender)
        if has("ابدأ", "شغّل", "شغل") and not has("شغلانة"):
            return self.cmd_start(sender)

        # 5) الحالة
        if any(k in low for k in ("الحالة", "status", "state", "فين الفيديو",
                                  "خلصت", "وصلت فين", "عملت ايه")):
            return self.cmd_status(sender)
        if low in ("مساعدة", "help", "?", "؟"):
            self._menu(sender, self.cfg.text("help"))
            return "help"
        # 5) أي كلام تاني: رد قصير وسؤال واحد
        self._menu(sender, self.cfg.text("not_understood"))
        return "not_understood"

    def _take_captions(self, sender, obj, filename, message_id):
        errors = capmod.validate(obj)
        if errors:
            self._say(sender, self.cfg.text("captions_invalid",
                                            errors="\n".join("- " + e for e in errors)))
            return "bad_captions"
        pending = self.store.get(self.pending_key(sender)) or {}
        pending["captions"] = {
            "data": capmod.normalize(obj),
            "filename": filename,
            "message_id": message_id,
            "at": self.clock(),
        }
        return self._continue_or_ask(sender, pending, need="video")

    # ------------------------------------------------------- أزرار ورسايل تفاعلية
    def _menu(self, sender, body):
        try:
            return self.wa.send_buttons(sender, body, MENU)
        except Exception:
            log.exception("الأزرار مش راضية تتبعت — بنبعت نص")
            return self._say(sender, body + "\n(شغّل / الحالة / إعدادات)")

    def on_interactive(self, sender, msg):
        inter = msg.get("interactive") or {}
        reply = inter.get("button_reply") or inter.get("list_reply") or {}
        rid = (reply.get("id") or "").strip()
        if rid == "go":
            return self.cmd_start(sender)
        if rid == "status":
            return self.cmd_status(sender)
        if rid == "settings":
            return self.send_settings(sender)
        if rid == "band":
            self._say(sender, self.cfg.text("ask_band"))
            return "ask_band"
        if rid == "nasheed":
            return self.toggle_nasheed(sender)
        if rid == "clip":
            self._say(sender, self.cfg.text("ask_clip"))
            return "ask_clip"
        if rid == "preview":
            return self.send_design_frame(sender)
        if rid == "delete":
            self.store.put(self.control_key("delete_pending"), {"at": self.clock()})
            self._say(sender, self.cfg.text("delete_confirm"))
            return "delete_confirm"
        self._menu(sender, self.cfg.text("not_understood"))
        return "unknown_interactive"

    def send_settings(self, sender):
        try:
            self.wa.send_list(sender, self.cfg.text("settings_intro"), SETTINGS_ROWS)
            return "settings"
        except Exception:
            log.exception("القائمة مش راضية تتبعت")
            self._say(sender, self.cfg.text("settings_intro_text"))
            return "settings_text"

    def cmd_status(self, sender):
        job = self.active_job(sender)
        pending = self.store.get(self.pending_key(sender)) or {}
        parts = []
        if job:
            stage = {"queued": "مستني الرندر يبدأ", "dispatched": "مستني الرندر يبدأ",
                     "rendering": "بيرندر دلوقتي"}.get(job.get("status"), job.get("status"))
            parts.append("شغال: %s" % stage)
        else:
            parts.append("مفيش رندر شغال")
        if "video" in pending and "captions" in pending:
            parts.append("فيه فيديو وكابشنات مستنيين — اكتب «ابدأ»")
        elif "video" in pending:
            parts.append("فيه فيديو مستني الكابشنات")
        elif "captions" in pending:
            parts.append("فيه كابشنات مستنية الفيديو")
        if self.stopped():
            parts.append("الاستقبال واقف — اكتب «ابدأ»")
        self._menu(sender, "\n".join(parts))
        return "status"

    def cmd_start(self, sender):
        was_stopped = self.stopped()
        self.set_stopped(False)
        pending = self.store.get(self.pending_key(sender)) or {}
        if "video" in pending and "captions" in pending:
            self.store.delete(self.pending_key(sender))
            if was_stopped:
                self._say(sender, self.cfg.text("resumed"))
            return self.start_job(sender, pending)
        if "video" in pending:
            self._say(sender, self.cfg.text("start_need_captions"))
            return "start_need_captions"
        if was_stopped:
            self._say(sender, self.cfg.text("resumed"))
            return "resumed"
        self._say(sender, self.cfg.text("start_nothing"))
        return "start_nothing"

    # ------------------------------------------------------------ تغيير التصميم
    def design_table(self):
        lines = []
        for path, meta in DESIGN_PARAMS.items():
            cur = _nested(self.design.spec, path)
            lines.append("- %s (%s): %s — %s" % (meta["label"], path, cur, meta["hint"]))
        return "\n".join(lines)

    def propose_design(self, text):
        m = re.search(r"([a-z_.]+)\s*[=:]\s*(.+)$", text.strip())
        if not m:
            return None
        path, raw = m.group(1).strip(), m.group(2).strip()
        meta = DESIGN_PARAMS.get(path)
        if not meta:
            return None
        try:
            value = meta["type"](raw)
        except (TypeError, ValueError):
            return None
        if meta["min"] is not None and not (meta["min"] <= value <= meta["max"]):
            return None
        old = _nested(self.design.spec, path)
        proposal = {"path": path, "value": value, "old": old, "at": self.clock()}
        self.store.put(self.control_key("design_proposal"), proposal)
        return proposal

    def apply_design(self, sender):
        proposal = self.store.get(self.control_key("design_proposal")) or {}
        path = proposal.get("path")
        if path not in DESIGN_PARAMS:
            self._say(sender, self.cfg.text("nothing_to_confirm"))
            return "no_proposal"
        owner, name = self.cfg.repo_owner, self.cfg.repo_name
        ref = self.cfg.get("repo.ref", "main")
        _sha, text = self.gh.get_file(owner, name, "design/spec.json", ref)
        if not text:
            self._say(sender, self.cfg.text("design_failed"))
            return "design_failed"
        spec = json.loads(text)
        _vsha, vtext = self.gh.get_file(owner, name, "design/versions.json", ref)
        versions = json.loads(vtext) if vtext else {"versions": []}
        versions.setdefault("versions", []).append({
            "version": len(versions["versions"]) + 1,
            "at": self.clock(),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "spec": spec,
        })
        new_spec = copy.deepcopy(spec)
        _set_nested(new_spec, path, proposal["value"])
        new_text = json.dumps(new_spec, ensure_ascii=False, indent=2)
        new_sha = hashlib.sha256(new_text.encode("utf-8")).hexdigest()
        try:
            self.gh.put_file(owner, name, "design/spec.json", new_text, ref,
                             "design: %s -> %s" % (path, proposal["value"]))
            self.gh.put_file(owner, name, "design/spec.sha256", new_sha + "\n", ref,
                             "design: lock for %s" % path)
            self.gh.put_file(owner, name, "design/versions.json",
                             json.dumps(versions, ensure_ascii=False, indent=2), ref,
                             "design: archive before %s" % path)
        except Exception:
            log.exception("حفظ التصميم فشل")
            self._say(sender, self.cfg.text("design_failed"))
            return "design_failed"
        self.store.delete(self.control_key("design_proposal"))
        self.store.put(self.control_key("design_busy"), {"until": self.clock() + 240})
        self._say(sender, self.cfg.text("design_saved", path=path, value=proposal["value"],
                                        version=len(versions["versions"]), fp=new_sha[:8]))
        return "design_saved"

    def revert_design(self, sender):
        owner, name = self.cfg.repo_owner, self.cfg.repo_name
        ref = self.cfg.get("repo.ref", "main")
        _s, vtext = self.gh.get_file(owner, name, "design/versions.json", ref)
        versions = json.loads(vtext) if vtext else {"versions": []}
        if not versions.get("versions"):
            self._say(sender, self.cfg.text("no_versions"))
            return "no_versions"
        last = versions["versions"].pop()
        spec_text = json.dumps(last["spec"], ensure_ascii=False, indent=2)
        sha = hashlib.sha256(spec_text.encode("utf-8")).hexdigest()
        try:
            self.gh.put_file(owner, name, "design/spec.json", spec_text, ref,
                             "design: revert to v%s" % last.get("version"))
            self.gh.put_file(owner, name, "design/spec.sha256", sha + "\n", ref,
                             "design: lock after revert")
            self.gh.put_file(owner, name, "design/versions.json",
                             json.dumps(versions, ensure_ascii=False, indent=2), ref,
                             "design: versions after revert")
        except Exception:
            log.exception("الرجوع فشل")
            self._say(sender, self.cfg.text("design_failed"))
            return "design_failed"
        self.store.put(self.control_key("design_busy"), {"until": self.clock() + 240})
        self._say(sender, self.cfg.text("design_reverted", version=last.get("version"),
                                        fp=sha[:8]))
        return "design_reverted"

    def toggle_nasheed(self, sender):
        cur = float(_nested(self.design.spec, "audio.bed_under_voice_db") or 0)
        new = 7.3 if cur >= 40 else 40.0
        self.store.put(self.control_key("design_proposal"),
                       {"path": "audio.bed_under_voice_db", "value": new, "old": cur,
                        "at": self.clock()})
        word = "تشغيل" if new < 40 else "إيقاف"
        self._say(sender, self.cfg.text("confirm_change", path="النشيد", old=cur,
                                        new="%s (%s)" % (new, word)))
        return "nasheed_proposal"

    def design_busy(self):
        rec = self.store.get(self.control_key("design_busy")) or {}
        return float(rec.get("until") or 0) > self.clock()

    # ------------------------------------------------------------ حذف البوت
    def confirm_pending(self, sender):
        if self.store.get(self.control_key("delete_pending")):
            return self.delete_bot(sender)
        if self.store.get(self.control_key("design_proposal")):
            return self.apply_design(sender)
        self._say(sender, self.cfg.text("nothing_to_confirm"))
        return "nothing_to_confirm"

    def delete_bot(self, sender):
        index = self.store.get(self.index_key()) or []
        removed = 0
        for rec in (index if isinstance(index, list) else []):
            jid = rec.get("job_id", "")
            if jid:
                self.store.delete(self.job_key(jid))
                removed += 1
        self.store.delete(self.index_key())
        self.store.delete(self.pending_key(sender))
        self.store.delete(self.active_key(sender))
        self.store.delete(self.control_key("delete_pending"))
        self.store.delete(self.control_key("design_proposal"))
        try:
            self.store.delete("seen.json")
        except Exception:
            log.exception("seen.json مش اتمسح")
        self.set_stopped(True)
        self.store.put(self.control_key("deleted"), {"at": self.clock()})
        self._say(sender, self.cfg.text("deleted", count=removed))
        return "deleted"

    # ------------------------------------------------------------------ تدفق
    def _continue_or_ask(self, sender, pending, need, drive=False, clip=None):
        window = float(self.cfg.get("job.pairing_window_s", 1800))
        now = self.clock()
        for part in ("video", "captions"):
            rec = pending.get(part)
            if rec and now - float(rec.get("at", 0)) > window:
                pending.pop(part, None)
        has_video = "video" in pending
        has_caps = "captions" in pending
        if has_video and has_caps:
            if self.stopped():
                self.store.put(self.pending_key(sender), pending)
                self._say(sender, self.cfg.text("stopped"))
                return "stopped"
            self.store.delete(self.pending_key(sender))
            return self.start_job(sender, pending)
        self.store.put(self.pending_key(sender), pending)
        if need == "captions":
            key = "drive_need_captions" if drive else "video_need_captions"
            self._say(sender, self.cfg.text(key))
        else:
            self._say(sender, self.cfg.text("captions_need_video"))
        return "waiting_for_" + need

    def active_job(self, sender):
        """مؤشر واحد لكل رقم. أي جوب عدّى المهلة يعتبر ميت ويتكنسل لوحده."""
        pointer = self.store.get(self.active_key(sender)) or {}
        job_id = pointer.get("job_id")
        if not job_id:
            return None
        job = self.store.get(self.job_key(job_id))
        if job and job.get("status") in ACTIVE:
            if self.job_age(job) <= self.active_timeout():
                return job
            log.warning("الجوب %s عدّى المهلة — بيتكنسل", job_id)
            self.finish(job, "failed", reason="timeout",
                        detail="الجوب عدّى %d ثانية من غير نتيجة" % self.active_timeout())
            return None
        self.store.delete(self.active_key(sender))
        return None

    def active_timeout(self):
        return float(self.cfg.get("job.active_timeout_s", 3600))

    def job_age(self, job):
        try:
            return max(0.0, float(self.clock()) - float(job.get("created_at") or 0))
        except (TypeError, ValueError):
            return 0.0

    # -------------------------------------------------------------- تحكم
    def stopped(self):
        return bool((self.store.get(self.control_key("stopped")) or {}).get("stopped"))

    def set_stopped(self, value):
        self.store.put(self.control_key("stopped"),
                       {"stopped": bool(value), "at": self.clock()})

    def cancel(self, sender):
        pointer = self.store.get(self.active_key(sender)) or {}
        job_id = pointer.get("job_id")
        job = self.store.get(self.job_key(job_id)) if job_id else None
        self.store.delete(self.pending_key(sender))
        if job and job.get("status") in ACTIVE:
            self.finish(job, "failed", reason="canceled", detail="الأمر جه من صاحب الرقم")
            return True
        self.store.delete(self.active_key(sender))
        return False

    def remember_job(self, job_id):
        index = self.store.get(self.index_key()) or []
        if not isinstance(index, list):
            index = []
        index.append({"job_id": job_id, "at": self.clock()})
        self.store.put(self.index_key(), index[-200:])

    def clear_old(self, sender):
        keep_h = float(self.cfg.get("job.keep_jobs_hours", 24))
        index = self.store.get(self.index_key()) or []
        removed = 0
        alive = []
        for rec in (index if isinstance(index, list) else []):
            job = self.store.get(self.job_key(rec.get("job_id", "")))
            if not job:
                continue
            age_h = self.job_age(job) / 3600.0
            if job.get("status") in FINAL and age_h > keep_h:
                self.store.delete(self.job_key(job["job_id"]))
                removed += 1
            else:
                alive.append(rec)
        self.store.put(self.index_key(), alive)
        self.store.delete(self.pending_key(sender))
        return removed

    def send_design_frame(self, sender):
        path = self.cfg.path("design", "preview.jpg")
        if not os.path.exists(path):
            self._say(sender, "معنديش صورة للتصميم دلوقتي.")
            return "no_design_frame"
        try:
            with open(path, "rb") as fh:
                data = fh.read()
            media_id = self.wa.upload_media(data, "image/jpeg", filename="design.jpg")
            self.wa.send_image(sender, media_id, self.cfg.text("design_frame_caption"))
            return "design_sent"
        except Exception:
            log.exception("مش قادر أبعت صورة التصميم")
            self._say(sender, "مش قادر أبعت صورة التصميم دلوقتي.")
            return "design_send_failed"

    def start_job(self, sender, pending):
        if self.design_busy():
            self._say(sender, self.cfg.text("design_busy"))
            return "design_busy"
        if int(self.cfg.get("job.max_active_jobs", 1)) > 0 and self.active_job(sender):
            self._say(sender, self.cfg.text("busy"))
            return "busy"
        job_id = self.new_job_id()
        video = pending["video"]
        job = {
            "job_id": job_id,
            "sender": sender,
            "created_at": self.clock(),
            "status": "queued",
            "design_fingerprint": self.design.fingerprint,
            "source": {
                "media_id": video.get("media_id"),
                "mime_type": video.get("mime_type", "video/mp4"),
                "file_size": video.get("file_size", 0),
            },
            "captions": pending["captions"]["data"],
            "captions_filename": pending["captions"].get("filename", "caps.json"),
            "history": [{"at": self.clock(), "status": "queued"}],
        }
        if video.get("drive_file_id"):
            job["source"]["drive_file_id"] = video["drive_file_id"]
            job["source"].pop("media_id", None)
        if pending.get("clip"):
            job["clip"] = pending["clip"]
        self.store.put(self.job_key(job_id), job)
        self.remember_job(job_id)
        self.store.put(self.active_key(sender), {"job_id": job_id, "at": self.clock()})
        self._say(sender, self.cfg.text("queued"))
        # الحالة بتتكتب dispatched قبل الـ dispatch، عشان كولباك سريع من الرندر
        # ميجيش قبلها ويتكتب فوقه
        job["status"] = "dispatched"
        job["history"].append({"at": self.clock(), "status": "dispatched"})
        self.store.put(self.job_key(job_id), job)
        try:
            self.dispatch(job)
        except Exception as exc:
            log.exception("dispatch فشل للجوب %s", job_id)
            self.finish(job, "failed", reason="callback_failed", detail=str(exc)[:200])
            return "dispatch_failed"
        return "queued"

    def dispatch(self, job):
        owner, name = self.cfg.repo_owner, self.cfg.repo_name
        if not owner or not name:
            raise RuntimeError("الريبو مش متظبط (GITHUB_REPO)")
        payload = {
            "job_id": job["job_id"],
            "media_id": job["source"].get("media_id"),
            "mime_type": job["source"]["mime_type"],
            "sender": job["sender"],
            "design_fingerprint": job["design_fingerprint"],
        }
        if job["source"].get("drive_file_id"):
            payload["drive_file_id"] = job["source"]["drive_file_id"]
        if job.get("clip"):
            payload["clip"] = job["clip"]
        # الرندر بياخد عنوان الكولباك وسره من هنا، مش من أسرار الريبو
        cb = self.cfg.get("callback.url")
        if cb:
            payload["callback_url"] = cb
        secret = (self.cfg.secrets.get("callback_secret") or "")
        if secret:
            payload["callback_secret"] = secret
        return self.gh.dispatch_render(owner, name, self.cfg.get("repo.event_type", "render"),
                                       payload, ref=self.cfg.get("repo.ref", "main"))

    def new_job_id(self):
        return "j%d%s" % (int(self.clock()), secrets.token_hex(3))

    # ------------------------------------------------------------------ كولباك
    def on_callback(self, payload):
        job_id = payload.get("job_id") or ""
        status = payload.get("status") or ""
        job = self.store.get(self.job_key(job_id))
        if not job:
            return "unknown_job", 404
        if status == "rendering":
            if job.get("status") in ACTIVE:
                job["status"] = "rendering"
                job.setdefault("history", []).append({"at": self.clock(), "status": "rendering"})
                self.store.put(self.job_key(job_id), job)
                self._say(job["sender"], self.cfg.text("rendering"))
                return "rendering", 200
            return "ignored", 200
        if status == "done":
            if job.get("status") in FINAL:
                return "duplicate", 200
            job["status"] = "done"
            job["result"] = {
                "master_link": payload.get("master_link"),
                "preview_media_id": payload.get("preview_media_id"),
                "duration_s": payload.get("duration_s"),
                "master_bytes": payload.get("master_bytes"),
                "preview_bytes": payload.get("preview_bytes"),
                "render_s": payload.get("render_s"),
            }
            job.setdefault("history", []).append({"at": self.clock(), "status": "done"})
            self.store.put(self.job_key(job_id), job)
            self.store.delete(self.active_key(job["sender"]))
            self.deliver(job)
            return "done", 200
        if status == "failed":
            if job.get("status") in FINAL:
                return "duplicate", 200
            self.finish(job, "failed", reason=payload.get("reason"),
                        detail=payload.get("detail"))
            return "failed", 200
        return "unknown_status", 400

    def finish(self, job, status, reason=None, detail=None):
        job["status"] = status
        job["reason"] = reason
        job["detail"] = (detail or "")[:500]
        job.setdefault("history", []).append({"at": self.clock(), "status": status,
                                              "reason": reason})
        self.store.put(self.job_key(job["job_id"]), job)
        self.store.delete(self.active_key(job["sender"]))
        text = self.cfg.text("failed", reason=self.reason_text(reason))
        self._say(job["sender"], text)

    def reason_text(self, code):
        return REASONS.get(code or "", "حصلت مشكلة مش معروفة (%s)." % (code or "بدون سبب"))

    def deliver(self, job):
        result = job.get("result") or {}
        sender = job["sender"]
        preview = result.get("preview_media_id")
        if preview:
            self.wa.send_video(sender, preview, self.cfg.text("done_video_caption"))
        link = result.get("master_link")
        if link:
            self._say(sender, self.cfg.text("done_link", link=link), preview_url=True)
        else:
            self._say(sender, self.cfg.text("failed",
                                            reason="الرندر خلص بس مفيش لينك للماستر."))

    # ------------------------------------------------------------------ أداة
    def _say(self, to, body, preview_url=False):
        if not body:
            return None
        try:
            return self.wa.send_text(to, body, preview_url=preview_url)
        except Exception:
            log.exception("مش قادر أبعت رسالة")
            return None
