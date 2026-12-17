"""مخزن الحالة: ملفات JSON صغيرة، ورا واجهة واحدة.

FileStore للتجربة المحلية، GitHubStore للإنتاج، MemoryStore للاختبارات.
"""
import json
import threading


class StoreError(Exception):
    pass


class Store:
    def get(self, key):
        raise NotImplementedError

    def put(self, key, obj):
        raise NotImplementedError

    def delete(self, key):
        raise NotImplementedError


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True)


class MemoryStore(Store):
    def __init__(self):
        self._d = {}
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            v = self._d.get(key)
        return json.loads(v) if v is not None else None

    def put(self, key, obj):
        with self._lock:
            self._d[key] = _dumps(obj)

    def delete(self, key):
        with self._lock:
            self._d.pop(key, None)

    def keys(self):
        with self._lock:
            return sorted(self._d)


class FileStore(Store):
    """للتجربة المحلية بس — القرص مش دائم على الاستضافات المجانية."""

    def __init__(self, root):
        import os
        self.root = root
        os.makedirs(root, exist_ok=True)
        self._lock = threading.Lock()

    def _path(self, key):
        import os
        p = os.path.join(self.root, key.replace("..", "_"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        return p

    def get(self, key):
        import os
        p = self._path(key)
        if not os.path.exists(p):
            return None
        with open(p, encoding="utf-8") as f:
            return json.load(f)

    def put(self, key, obj):
        with self._lock:
            with open(self._path(key), "w", encoding="utf-8") as f:
                f.write(_dumps(obj))

    def delete(self, key):
        import os
        p = self._path(key)
        if os.path.exists(p):
            os.remove(p)

    def keys(self, prefix=""):
        import os
        base = os.path.join(self.root, prefix)
        out = []
        for dirpath, _dirs, files in os.walk(base if os.path.isdir(base) else self.root):
            for fn in files:
                rel = os.path.relpath(os.path.join(dirpath, fn), self.root).replace(os.sep, "/")
                out.append(rel)
        return sorted(out)


class GitHubStore(Store):
    """التخزين في الريبو، مع كاش في الذاكرة.

    الكاش ضروري: رسالتين ورا بعض (كابشنات ثم فيديو) ممكن تقرأ نسخة قديمة من
    GitHub قبل ما الـ commit يظهر، فالكتابة بتتقرأ من الذاكرة على طول.
    """

    def __init__(self, gh, owner, repo, ref, base_dir="state"):
        self.gh = gh
        self.owner = owner
        self.repo = repo
        self.ref = ref
        self.base_dir = base_dir.strip("/")
        self._cache = {}
        self._lock = threading.Lock()

    def _path(self, key):
        key = key.lstrip("/")
        return "%s/%s" % (self.base_dir, key) if self.base_dir else key

    def get(self, key):
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        _sha, text = self.gh.get_file(self.owner, self.repo, self._path(key), self.ref)
        if not text:
            return None
        try:
            obj = json.loads(text)
        except ValueError:
            return None
        with self._lock:
            self._cache.setdefault(key, obj)
        return obj

    def put(self, key, obj):
        self.gh.put_file(self.owner, self.repo, self._path(key), _dumps(obj), self.ref,
                         "state: %s" % key)
        with self._lock:
            self._cache[key] = json.loads(_dumps(obj))

    def delete(self, key):
        self.gh.delete_file(self.owner, self.repo, self._path(key), self.ref, "state: rm %s" % key)
        with self._lock:
            self._cache[key] = None


class SeenLog:
    """قائمة الرسايل اللي اتشافت — واتساب بيعيد تسليم نفس الرسالة لو ماردناش بسرعة."""

    def __init__(self, store, path="seen.json", limit=400):
        self.store = store
        self.path = path
        self.limit = limit
        self._lock = threading.Lock()

    def check_and_add(self, message_id):
        """True لو الرسالة جديدة (وسجّلها)، False لو مكررة."""
        if not message_id:
            return True
        with self._lock:
            data = self.store.get(self.path) or {"ids": []}
            ids = data.get("ids", [])
            if message_id in ids:
                return False
            ids.append(message_id)
            data["ids"] = ids[-self.limit:]
            self.store.put(self.path, data)
            return True
