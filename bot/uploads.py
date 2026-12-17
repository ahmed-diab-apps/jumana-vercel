"""رفع ملفات كبيرة (لحد ~300 ميجا) على /apps/upload.

العقد:
  OPTIONS /apps/upload            -> 204 + CORS (content-type, x-upload-key)
  POST    /apps/upload?name=...   X-Upload-Key + body خام (octet-stream)
          -> {"ok":true,"url":".../apps/<name>","bytes":N}
  PUT     /apps/upload?name=...&offset=N   (بديل لما الاتصال يقطع)
  POST    /apps/upload/commit?name=...     -> نفس رد الـ POST الكامل

الجسم بيتكتب على القرص chunk بشunk (مش بيتحجز في الذاكرة)، وبعد الاكتمال الملف
بيتقسم لأجزاء < 100 ميجا وبتتحفظ في الريبو تحت static/apps/<name>.part-NN
(زي ما الـAPK اتنشر)، وكمان بتتكتب محليًا عشان تخدم على طول.
"""
import hashlib
import logging
import os
import random
import shutil
import threading
import time

NAME_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")


def part_bytes():
    return int(os.environ.get("UPLOAD_PART_BYTES", str(30 * 1024 ** 2)))


def work_dir():
    return os.environ.get("UPLOAD_DIR", "/tmp/uploads")


def max_bytes():
    return int(os.environ.get("UPLOAD_MAX_BYTES", str(400 * 1024 ** 2)))

log = logging.getLogger("uploads")
_LOCK = threading.Lock()

# المسافة بين كتابة جزء وجزء على GitHub (ثواني) — أقل من كده الـAPI بيرمي
# secondary rate limit لما تكون الأجزاء كبيرة ومتتالية.
PART_DELAY = float(os.environ.get("UPLOAD_PART_DELAY", "4"))
RETRY_BUDGET = int(os.environ.get("UPLOAD_RETRY_BUDGET", "7"))


class UploadCommitError(Exception):
    """فشل حفظ الأجزاء في الريبو، ومعاه اللي GitHub قاله والأجزاء اللي نجحت."""

    def __init__(self, message, status=None, body="", parts_done=0, parts_total=0):
        self.status = status
        self.body = body
        self.parts_done = parts_done
        self.parts_total = parts_total
        super().__init__(message)


def _sleep(seconds):
    time.sleep(seconds)


def _retryable(exc):
    """403/429/5xx دائمًا، و422 بس لو الرسالة بتقول rate limit أو abuse."""
    status = getattr(exc, "status", None)
    body = (getattr(exc, "body", "") or "").lower()
    if status in (403, 429, 500, 502, 503, 504, 408):
        return True
    if status == 422:
        return any(k in body for k in ("rate limit", "abuse", "retry", "temporarily"))
    return False


def safe_name(name):
    name = (name or "").strip()
    if not name or len(name) > 80 or any(c not in NAME_CHARS for c in name):
        return None
    if name.startswith("."):
        return None
    return name


def raw_path(name):
    return os.path.join(work_dir(), name + ".upload")


def part_paths(name, root):
    out, i = [], 0
    while True:
        p = os.path.join(root, "%s.part-%02d" % (name, i))
        if not os.path.exists(p):
            break
        out.append(p)
        i += 1
    return out


def receive(name, stream):
    """بيستقبل الجسم كامل ويكتبه على القرص. بيرجع عدد البايتات."""
    os.makedirs(work_dir(), exist_ok=True)
    dst = raw_path(name)
    got = 0
    with _LOCK, open(dst, "wb") as f:
        while True:
            block = stream.read(1 << 20)
            if not block:
                break
            got += len(block)
            if got > max_bytes():
                raise ValueError("الملف أكبر من الحد (%d بايت)" % max_bytes())
            f.write(block)
    return got


def append(name, offset, stream):
    os.makedirs(work_dir(), exist_ok=True)
    dst = raw_path(name)
    with _LOCK:
        cur = os.path.getsize(dst) if os.path.exists(dst) else 0
        if offset != cur:
            return {"ok": False, "received": cur, "error": "offset مش مطابق"}, 409
        got = cur
        with open(dst, "ab") as f:
            while True:
                block = stream.read(1 << 20)
                if not block:
                    break
                got += len(block)
                if got > max_bytes():
                    raise ValueError("الملف أكبر من الحد")
                f.write(block)
    return {"ok": True, "received": got}, 200


def progress_key(name):
    return "uploads/%s.json" % name


def _progress(store, name, sha, size, nparts):
    """يقرأ تقدّم الحفظ. لو الملف اتغيّر (sha مختلف) بيبدأ من الأول."""
    cur = None
    if store is not None:
        try:
            cur = store.get(progress_key(name))
        except Exception:  # noqa: BLE001
            cur = None
    if not cur or cur.get("sha256") != sha or cur.get("size") != size:
        cur = {"sha256": sha, "size": size, "parts_total": nparts, "done": {}}
    cur.setdefault("done", {})
    return cur


def _save_progress(store, name, prog):
    if store is None:
        return
    try:
        store.put(progress_key(name), prog)
    except Exception:  # noqa: BLE001
        pass


def commit(name, gh, owner, repo, ref, static_root, store=None, message=None):
    """يقسم الملف ويكتبه في الريبو (مع إعادة محاولة) + محليًا.

    بيرجع (path, bytes, sha256, parts). لو فشل بيرمي UploadCommitError ومعاه
    الأجزاء اللي نجحت — مش بيتمسح منها حاجة عشان الرفع يكمّل بعدين.
    """
    src = raw_path(name)
    if not os.path.exists(src):
        return None
    size = os.path.getsize(src)
    digest = hashlib.sha256()
    with open(src, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    sha = digest.hexdigest()

    per = part_bytes()
    nparts = max(1, (size + per - 1) // per)
    prog = _progress(store, name, sha, size, nparts)
    os.makedirs(static_root, exist_ok=True)

    parts, i = [], 0
    with open(src, "rb") as f:
        while True:
            block = f.read(per)
            if not block:
                break
            pname = "%s.part-%02d" % (name, i)
            parts.append(pname)
            local = os.path.join(static_root, pname)
            if not os.path.exists(local) or os.path.getsize(local) != len(block):
                with open(local, "wb") as out:
                    out.write(block)
            bsha = hashlib.sha256(block).hexdigest()
            done = prog["done"].get(str(i))
            if done != bsha:
                if gh and owner and repo:
                    _commit_part(gh, owner, repo, pname, block, ref,
                                 message or ("apps: upload %s part %02d" % (name, i)),
                                 name, i, nparts, prog, store)
                prog["done"][str(i)] = bsha
                _save_progress(store, name, prog)
                if i + 1 < nparts and PART_DELAY > 0:
                    _sleep(PART_DELAY)
            i += 1

    _verify_parts(gh, owner, repo, ref, parts, src, sha)

    if len(parts) == 1:
        shutil.copyfile(os.path.join(static_root, parts[0]),
                        os.path.join(static_root, name))
    if store is not None:
        try:
            store.delete(progress_key(name))
        except Exception:  # noqa: BLE001
            pass
    return "/apps/%s" % name, size, sha, parts


def _verify_parts(gh, owner, repo, ref, parts, src, sha):
    """يتأكد إن كل جزء فعلًا في الريبو بحجمه الصح، وإن تجميعه يطلع نفس البصمة."""
    if not (gh and owner and repo):
        return
    meta_fn = getattr(gh, "file_meta", None)
    if meta_fn is None:
        return
    for pname in parts:
        meta = meta_fn(owner, repo, "static/apps/" + pname, ref)
        if not meta or meta[1] is None:
            raise UploadCommitError("الجزء %s مش في الريبو بعد الكتابة" % pname,
                                    body="missing in git tree", parts_total=len(parts))
    digest = hashlib.sha256()
    with open(src, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    if digest.hexdigest() != sha:
        raise UploadCommitError("بصمة الملف مش مطابقة بعد الكتابة",
                                body="sha mismatch", parts_total=len(parts))


def _commit_part(gh, owner, repo, pname, block, ref, message, name, index, nparts, prog, store):
    """يكتب جزء واحد بإعادة محاولة وتباعد، وبيرمي UploadCommitError لو خلصت المحاولات."""
    # لو الجزء اتحفظ قبل كده بنفس الحجم (إعادة محاولة بعد قطع اتصال) مش بنكتبه تاني
    meta_fn = getattr(gh, "file_meta", None)
    if meta_fn is not None:
        meta = meta_fn(owner, repo, "static/apps/" + pname, ref)
        if meta and meta[1] == len(block):
            log.info("الجزء %s موجود بالفعل بنفس الحجم — تخطي", pname)
            return True
    last = None
    for attempt in range(RETRY_BUDGET):
        try:
            gh.put_file_bytes(owner, repo, "static/apps/" + pname, block, ref, message)
            if attempt:
                log.info("الجزء %s نجح بعد %d محاولات", pname, attempt + 1)
            return
        except Exception as exc:  # noqa: BLE001
            last = exc
            if not _retryable(exc) or attempt == RETRY_BUDGET - 1:
                raise UploadCommitError(
                    "حفظ الجزء %s فشل: %s" % (pname, str(exc)[:300]),
                    status=getattr(exc, "status", None),
                    body=(getattr(exc, "body", "") or str(exc))[:800],
                    parts_done=len(prog.get("done", {})), parts_total=nparts)
            wait = min(3.0 * (2 ** attempt), 90) + random.uniform(0, 1.5)
            log.warning("الجزء %s فشل (%s) — إعادة بعد %.1f ثانية", pname, str(exc)[:120], wait)
            _sleep(wait)
    raise UploadCommitError("حفظ الجزء %s فشل" % pname,
                            body=(getattr(last, "body", "") or "")[:800],
                            parts_done=len(prog.get("done", {})), parts_total=nparts)
