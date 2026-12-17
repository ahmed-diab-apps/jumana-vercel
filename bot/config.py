"""تحميل إعدادات البوت + الأسرار من متغيرات البيئة.

قاعدة واحدة: مفيش قيمة تصميم هنا. التصميم كله في design/spec.json ومربوط ببصمة.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ConfigError(Exception):
    pass


def _env(name, default=None):
    v = os.environ.get(name)
    if v is not None:
        v = v.strip()
    return default if v is None or v == "" else v


def _split(name):
    raw = _env(name, "")
    return [p.strip() for p in raw.split(",") if p.strip()]


class Config:
    def __init__(self, data, root=ROOT):
        self.data = data
        self.root = root

    # ---------------- تحميل
    @classmethod
    def load(cls, path=None, root=ROOT):
        path = path or os.path.join(root, "config", "bot.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        cfg = cls(data, root=root)
        cfg.apply_env()
        cfg.validate()
        return cfg

    def apply_env(self):
        wa = self.data.setdefault("whatsapp", {})
        repo = self.data.setdefault("repo", {})
        drive = self.data.setdefault("drive", {})
        job = self.data.setdefault("job", {})

        if _env("WA_API_BASE"):
            wa["api_base"] = _env("WA_API_BASE")
        if _env("WA_GRAPH_VERSION"):
            wa["graph_version"] = _env("WA_GRAPH_VERSION")
        if _env("ALLOWED_SENDERS"):
            wa["allowed_senders"] = _split("ALLOWED_SENDERS")
        if _env("GITHUB_REPO"):
            repo["slug"] = _env("GITHUB_REPO")
        if _env("GITHUB_REF"):
            repo["ref"] = _env("GITHUB_REF")
        if _env("DRIVE_FOLDER_ID"):
            drive["folder_id"] = _env("DRIVE_FOLDER_ID")
        if _env("CALLBACK_URL"):
            self.data.setdefault("callback", {})["url"] = _env("CALLBACK_URL")
        elif _env("RENDER_EXTERNAL_URL"):
            self.data.setdefault("callback", {})["url"] = \
                _env("RENDER_EXTERNAL_URL").rstrip("/") + "/internal/callback"
        if _env("MAX_SOURCE_BYTES"):
            job["max_source_bytes"] = int(_env("MAX_SOURCE_BYTES"))

    def validate(self):
        repo = self.data.get("repo", {})
        if repo.get("slug") and "/" not in repo["slug"]:
            raise ConfigError("GITHUB_REPO لازم يكون owner/name")

    # ---------------- وصول
    def get(self, dotted, default=None):
        cur = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def text(self, key, **kw):
        tpl = self.data.get("texts", {}).get(key, "")
        return tpl.format(**kw) if kw else tpl

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    @property
    def repo_owner(self):
        slug = self.data.get("repo", {}).get("slug", "")
        return slug.split("/")[0] if "/" in slug else ""

    @property
    def repo_name(self):
        slug = self.data.get("repo", {}).get("slug", "")
        return slug.split("/")[1] if "/" in slug else ""

    @property
    def secrets(self):
        return {
            "wa_token": _env("WA_TOKEN", ""),
            "wa_phone_number_id": _env("WA_PHONE_NUMBER_ID", ""),
            "wa_app_secret": _env("WA_APP_SECRET", ""),
            "wa_verify_token": _env("WA_VERIFY_TOKEN", ""),
            "github_token": _env("GITHUB_TOKEN", ""),
            "callback_secret": _env("CALLBACK_SECRET", ""),
        }


def load(path=None, root=ROOT):
    return Config.load(path=path, root=root)
