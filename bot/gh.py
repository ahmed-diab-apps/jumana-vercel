"""عميل GitHub: dispatch للـ workflow + قراءة/كتابة ملفات الحالة في الريبو.

الحالة بتتخزن كملفات صغيرة في الريبو نفسه، عشان مفيش خدمة زيادة (ولا فلوس زيادة)
والمعلومة تفضل موجودة لو الاستضافة نامت أو عملت restart.
"""
import base64
import json
import time
import urllib.error
import urllib.request


class GitHubError(Exception):
    def __init__(self, status, body, path=""):
        self.status = status
        self.body = body
        self.path = path
        super().__init__("GitHub %s %s: %s" % (status, path, body[:400]))


def _urllib_transport(method, url, headers, body, timeout=30):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class GitHub:
    def __init__(self, token, api_base="https://api.github.com", transport=None, timeout=30):
        self.token = (token or "").strip()
        self.api_base = api_base.rstrip("/")
        self.transport = transport or _urllib_transport
        self.timeout = timeout

    def request(self, method, path, body=None, retries=0):
        url = self.api_base + path
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "montage-bot",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        last = None
        for attempt in range(retries + 1):
            status, raw = self.transport(method, url, headers, data, self.timeout)
            if 200 <= status < 300:
                if not raw:
                    return {}
                try:
                    return json.loads(raw.decode("utf-8"))
                except ValueError:
                    return {"raw": raw.decode("utf-8", "replace")}
            last = GitHubError(status, raw.decode("utf-8", "replace")[:800], path)
            if status in (409, 422, 500, 502, 503) and attempt < retries:
                time.sleep(0.6 * (attempt + 1))
                continue
            raise last
        raise last

    # ---------------- dispatch
    def dispatch_render(self, owner, repo, event_type, payload, ref=None):
        body = {"event_type": event_type, "client_payload": payload}
        if ref:
            body["client_payload"]["ref"] = ref
        return self.request("POST", "/repos/%s/%s/dispatches" % (owner, repo), body)

    # ---------------- محتوى الريبو
    def get_file(self, owner, repo, path, ref):
        try:
            j = self.request("GET", "/repos/%s/%s/contents/%s?ref=%s" % (owner, repo, path, ref))
        except GitHubError as e:
            if e.status == 404:
                return None, None
            raise
        if isinstance(j, list):
            return None, None
        content = j.get("content", "")
        text = base64.b64decode(content).decode("utf-8") if content else ""
        return j.get("sha"), text

    def file_meta(self, owner, repo, path, ref):
        """(sha, size) للملف في الريبو من غير ما ينزّل محتواه."""
        try:
            j = self.request("GET", "/repos/%s/%s/contents/%s?ref=%s" % (owner, repo, path, ref))
        except GitHubError as e:
            if e.status == 404:
                return None
        if not isinstance(j, dict):
            return None
        return j.get("sha"), j.get("size")

    def get_file_bytes(self, owner, repo, path, ref):
        """محتوى ملف من الريبو كـbytes (بيرجع None لو مش موجود)."""
        import urllib.error
        import urllib.parse
        import urllib.request
        url = "%s/repos/%s/%s/contents/%s?ref=%s" % (
            self.api_base, owner, repo, urllib.parse.quote(path), ref)

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        headers = {"Accept": "application/vnd.github.raw", "User-Agent": "montage-bot"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        try:
            resp = opener.open(urllib.request.Request(url, headers=headers), timeout=180)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code in (301, 302, 303, 307, 308):
                location = exc.headers.get("Location")
                if not location:
                    return None
                resp = urllib.request.urlopen(
                    urllib.request.Request(location, headers={"User-Agent": "montage-bot"}),
                    timeout=300)
                try:
                    return resp.read()
                finally:
                    resp.close()
            raise
        try:
            return resp.read()
        finally:
            resp.close()

    def put_file(self, owner, repo, path, text, ref, message):
        body = {
            "message": message,
            "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
            "branch": ref,
        }
        sha, _ = self.get_file(owner, repo, path, ref)
        if sha:
            body["sha"] = sha
        return self.request("PUT", "/repos/%s/%s/contents/%s" % (owner, repo, path), body, retries=3)

    def put_file_bytes(self, owner, repo, path, data, ref, message):
        """نفس put_file لكن للبايتات (من غير أي تحويل نصي)."""
        body = {"message": message,
                "content": base64.b64encode(data).decode("ascii"),
                "branch": ref}
        try:
            sha, _ = self.get_file(owner, repo, path, ref)
        except Exception:  # ملف باينري: get_file بيفك النص utf-8 وبيفشل
            sha = None
        if not sha:
            meta = self.file_meta(owner, repo, path, ref)
            sha = meta[0] if meta else None
        if sha:
            body["sha"] = sha
        return self.request("PUT", "/repos/%s/%s/contents/%s" % (owner, repo, path),
                            body, retries=3)

    def delete_file(self, owner, repo, path, ref, message):
        sha, _ = self.get_file(owner, repo, path, ref)
        if not sha:
            return None
        return self.request(
            "DELETE", "/repos/%s/%s/contents/%s" % (owner, repo, path),
            {"message": message, "branch": ref, "sha": sha})
