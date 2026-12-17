"""عميل WhatsApp Cloud API — stdlib بس، عشان يشتغل على أي استضافة مجانية.

كل اللي بيحصل هنا: كلام نصي، فيديو بمعرّف ميديا، تنزيل الميديا اللي هو بعتها.
مفيش أي نشر ولا أي مستلم غير الرقم المسموح.
"""
import json
import mimetypes
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid


class WhatsAppError(Exception):
    def __init__(self, status, body, path=""):
        self.status = status
        self.body = body
        self.path = path
        super().__init__("WhatsApp %s %s: %s" % (status, path, str(body)[:500]))


def _urllib_transport(method, url, headers, body, timeout=120):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except urllib.error.URLError as e:
        return 0, str(e).encode("utf-8")


def _multipart(fields, files):
    """fields: dict[str,str]  |  files: dict[name] = (filename, mime, bytes)"""
    boundary = "----montagebot" + uuid.uuid4().hex
    out = []
    for name, value in fields.items():
        out.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                    % (boundary, name, value)).encode("utf-8"))
    for name, (filename, mime, data) in files.items():
        out.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
                    "Content-Type: %s\r\n\r\n" % (boundary, name, filename, mime)).encode("utf-8"))
        out.append(data)
        out.append(b"\r\n")
    out.append(("--%s--\r\n" % boundary).encode("utf-8"))
    return b"".join(out), "multipart/form-data; boundary=" + boundary


class WhatsApp:
    def __init__(self, token, phone_number_id, api_base="https://graph.facebook.com",
                 version="v23.0", transport=None, timeout=120):
        self.token = (token or "").strip()
        self.phone_number_id = phone_number_id
        self.api_base = api_base.rstrip("/")
        self.version = version
        self.transport = transport or _urllib_transport
        self.timeout = timeout

    # ---------------- أساسيات
    def _url(self, path):
        return "%s/%s/%s" % (self.api_base, self.version, path.lstrip("/"))

    def _call(self, method, path, body=None, content_type="application/json", raw=False):
        url = path if path.startswith("http") else self._url(path)
        headers = {"Authorization": "Bearer " + self.token, "User-Agent": "montage-bot"}
        if body is not None and not raw:
            body = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = content_type
        elif body is not None and raw:
            headers["Content-Type"] = content_type
        status, data = self.transport(method, url, headers, body, self.timeout)
        if status == 0:
            raise WhatsAppError(0, data.decode("utf-8", "replace"), path)
        if not (200 <= status < 300):
            raise WhatsAppError(status, data.decode("utf-8", "replace"), path)
        if not data:
            return {}
        try:
            return json.loads(data.decode("utf-8"))
        except ValueError:
            return {"raw": data}

    # ---------------- رسايل
    def send_text(self, to, body, preview_url=False):
        return self._call("POST", "%s/messages" % self.phone_number_id, {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "text",
            "text": {"preview_url": bool(preview_url), "body": body[:4096]},
        })

    def send_video(self, to, media_id, caption=""):
        return self._call("POST", "%s/messages" % self.phone_number_id, {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "video",
            "video": {"id": media_id, "caption": (caption or "")[:1024]},
        })

    def send_image(self, to, media_id, caption=""):
        body = {"messaging_product": "whatsapp", "to": to, "type": "image",
                "image": {"id": media_id}}
        if caption:
            body["image"]["caption"] = caption
        return self._call("POST", "%s/messages" % self.phone_number_id, body)

    def send_buttons(self, to, body, buttons, header=""):
        """أزرار رد سريعة: 3 كحد أقصى، 20 حرف للزرار."""
        btns = [{"type": "reply",
                 "reply": {"id": b["id"], "title": (b["title"] or "")[:20]}}
                for b in buttons[:3]]
        payload = {"messaging_product": "whatsapp", "to": to, "type": "interactive",
                   "interactive": {"type": "button", "body": {"text": (body or "")[:1024]},
                                   "action": {"buttons": btns}}}
        if header:
            payload["interactive"]["header"] = {"type": "text", "text": header[:60]}
        return self._call("POST", "%s/messages" % self.phone_number_id, payload)

    def send_list(self, to, body, rows, button_text="اختار", header="",
                  section_title="الإعدادات"):
        """قائمة اختيار: 10 صفوف كحد أقصى، 24 حرف للعنوان و72 للوصف."""
        rws = [{"id": r["id"], "title": (r["title"] or "")[:24],
                "description": (r.get("description") or "")[:72]} for r in rows[:10]]
        payload = {"messaging_product": "whatsapp", "to": to, "type": "interactive",
                   "interactive": {"type": "list", "body": {"text": (body or "")[:1024]},
                                   "action": {"button": (button_text or "")[:20],
                                              "sections": [{"title": section_title[:24],
                                                            "rows": rws}]}}}
        if header:
            payload["interactive"]["header"] = {"type": "text", "text": header[:60]}
        return self._call("POST", "%s/messages" % self.phone_number_id, payload)

    def mark_read(self, message_id):
        try:
            return self._call("POST", "%s/messages" % self.phone_number_id, {
                "messaging_product": "whatsapp",
                "status": "read",
                "message_id": message_id,
            })
        except WhatsAppError:
            return None

    # ---------------- ميديا
    def get_media(self, media_id):
        return self._call("GET", media_id)

    def download_media(self, media_id, max_bytes=None):
        meta = self.get_media(media_id)
        url = meta.get("url")
        if not url:
            raise WhatsAppError(0, "مفيش url للميديا %s" % media_id, media_id)
        size = meta.get("file_size")
        if max_bytes and size and int(size) > max_bytes:
            raise WhatsAppError(413, "الميديا أكبر من الحد: %s" % size, media_id)
        status, data = self.transport("GET", url, {"Authorization": "Bearer " + self.token}, None,
                                      self.timeout)
        if status != 200:
            raise WhatsAppError(status, data.decode("utf-8", "replace")[:500], media_id)
        if max_bytes and len(data) > max_bytes:
            raise WhatsAppError(413, "الميديا أكبر من الحد بعد التنزيل: %d" % len(data), media_id)
        return data, meta.get("mime_type", "application/octet-stream")

    def upload_media(self, data, mime, filename="upload.bin"):
        body, ctype = _multipart({"messaging_product": "whatsapp", "type": mime},
                                 {"file": (filename, mime, data)})
        j = self._call("POST", "%s/media" % self.phone_number_id, body,
                       content_type=ctype, raw=True)
        mid = j.get("id")
        if not mid:
            raise WhatsAppError(0, "الرفع رجع بدون معرّف: %s" % j, "media")
        return mid
