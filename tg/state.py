# -*- coding: utf-8 -*-
"""حالة جومانا: إعدادات كل جروب + أعضاؤه + الإحصائيات.

التخزين: dict في الذاكرة + كتابة على مخزن (GitHub في الإنتاج، ملفات في التجربة).
الكتابة بتتأجل (debounce) عشان كل رسالة ما تعملش commit.
"""
import copy
import logging
import threading
import time

log = logging.getLogger("tg.state")

STATE_KEY = "tg/state.json"
STATE_VERSION = 1
MAX_MEMBERS = 5000

DEFAULT_SETTINGS = {
    "welcome": {"on": True, "text": ""},
    "captcha": {"on": True, "mode": "button", "timeout": 180, "action": "kick"},
    "antiflood": {"on": True, "limit": 7, "window": 12, "mute_for": 300},
    "antispam": {"on": True, "repeat": 3, "span": 45, "emoji_limit": 14},
    "antilink": {"on": True, "allow": [], "action": "delete"},
    "antiforward": {"on": False},
    "locks": {"photo": False, "video": False, "sticker": False, "gif": False,
              "voice": False, "audio": False, "forward": False, "username": False,
              "bots": True, "media": False},
    "economy": {"on": True, "per_msg": 2, "salary": 200, "interest": 0.02},
    "owner_only": False,
    "slowmode": {"on": False, "seconds": 10},
    "admin_leave": {"on": False},
    "cleanup": {"on": False, "minutes": 60, "exempt": []},
    "antiraid": {"on": True, "joins": 6, "window": 120},
    "whisper": {"on": True},
    "games": {"on": True},
}


def _blank_member(name=""):
    return {"name": name, "wallet": 0, "bank": 0, "points": 0, "msgs": 0,
            "wins": 0, "warns": 0, "last_salary": 0, "last_rob": 0,
            "last_seen": 0, "bank_ts": 0, "join_ts": 0, "mute_until": 0,
            "notes": ""}


def _blank_chat(chat_id, title="", ctype="group"):
    return {
        "id": int(chat_id),
        "title": title or "",
        "type": ctype or "group",
        "owner": 0,
        "settings": copy.deepcopy(DEFAULT_SETTINGS),
        "members": {},
        "stats": {"msgs": 0, "joins": 0, "games": 0, "actions": 0,
                  "day": time.strftime("%Y-%m-%d", time.gmtime()), "msgs_today": 0,
                  "by_user": {}},
        "bans": {},
        "actions": [],
        "created": int(time.time()),
    }


def _merge_settings(base, patch):
    """دمج إعدادات محفوظة مع الافتراضيات (عشان الإضافات الجديدة تشتغل)."""
    out = copy.deepcopy(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key].update(value)
        else:
            out[key] = value
    return out


class State:
    def __init__(self, store=None, key=STATE_KEY, clock=time.time, flush_interval=240):
        self.store = store
        self.key = key
        self.clock = clock
        self.flush_interval = flush_interval
        self.data = {"v": STATE_VERSION, "chats": {}}
        self._lock = threading.RLock()
        self._dirty = False
        self._last_flush = 0
        self.loaded = False

    # ------------------------------------------------------------ تحميل/حفظ
    def load(self):
        with self._lock:
            raw = None
            if self.store is not None:
                try:
                    raw = self.store.get(self.key)
                except Exception:  # noqa: BLE001
                    log.exception("قراءة الحالة فشلت")
                    raw = None
            if isinstance(raw, dict) and isinstance(raw.get("chats"), dict):
                self.data = raw
                for chat in self.data["chats"].values():
                    chat["settings"] = _merge_settings(DEFAULT_SETTINGS, chat.get("settings"))
                    chat.setdefault("members", {})
                    chat.setdefault("stats", _blank_chat(0)["stats"])
                    chat.setdefault("bans", {})
                    chat.setdefault("actions", [])
            self.loaded = True
            self._dirty = False
            return self.data

    def save(self, force=False):
        with self._lock:
            if not self._dirty and not force:
                return False
            if self.store is None:
                self._dirty = False
                return False
            if not force and (self.clock() - self._last_flush) < self.flush_interval:
                return False
            snapshot = copy.deepcopy(self.data)
            self._dirty = False
            self._last_flush = self.clock()
        try:
            self.store.put(self.key, snapshot)
            return True
        except Exception:  # noqa: BLE001
            log.exception("حفظ الحالة فشل")
            with self._lock:
                self._dirty = True
            return False

    def touch(self):
        with self._lock:
            self._dirty = True

    @property
    def dirty(self):
        return self._dirty

    # ------------------------------------------------------------ جروبات
    def chat(self, chat_id, title=None, ctype=None):
        key = str(int(chat_id))
        with self._lock:
            chat = self.data["chats"].get(key)
            if chat is None:
                chat = _blank_chat(chat_id, title or "", ctype or "group")
                self.data["chats"][key] = chat
                self._dirty = True
            else:
                if title and chat.get("title") != title:
                    chat["title"] = title
                    self._dirty = True
                if ctype and chat.get("type") != ctype:
                    chat["type"] = ctype
            return chat

    def get_chat(self, chat_id):
        with self._lock:
            return self.data["chats"].get(str(int(chat_id)))

    def chats(self):
        with self._lock:
            return list(self.data["chats"].values())

    def settings(self, chat_id):
        return self.chat(chat_id)["settings"]

    def set_setting(self, chat_id, group, key, value):
        chat = self.chat(chat_id)
        with self._lock:
            chat["settings"].setdefault(group, {})[key] = value
            self._dirty = True

    # ------------------------------------------------------------ أعضاء
    def member(self, chat_id, user_id, name=None):
        chat = self.chat(chat_id)
        key = str(int(user_id))
        with self._lock:
            m = chat["members"].get(key)
            if m is None:
                m = _blank_member(name or "")
                chat["members"][key] = m
                self._dirty = True
            elif name and m.get("name") != name:
                m["name"] = name
            return m

    def get_member(self, chat_id, user_id):
        chat = self.get_chat(chat_id)
        if not chat:
            return None
        return chat["members"].get(str(int(user_id)))

    def prune_members(self, chat_id):
        """مش بنكبر بلا حدود: بنشيل الأقل تفاعلًا اللي معندهمش رصيد."""
        chat = self.get_chat(chat_id)
        if not chat:
            return 0
        members = chat["members"]
        if len(members) <= MAX_MEMBERS:
            return 0
        items = sorted(members.items(),
                       key=lambda kv: (kv[1].get("last_seen") or 0, kv[1].get("msgs") or 0))
        drop = len(members) - MAX_MEMBERS
        removed = 0
        for key, m in items:
            if removed >= drop:
                break
            if (m.get("wallet") or 0) == 0 and (m.get("bank") or 0) == 0 and (m.get("msgs") or 0) < 3:
                del members[key]
                removed += 1
        with self._lock:
            if removed:
                self._dirty = True
        return removed

    # ------------------------------------------------------------ إحصائيات
    def count_message(self, chat_id, user_id, name, per_msg_coins=2):
        chat = self.chat(chat_id)
        now = int(self.clock())
        with self._lock:
            stats = chat["stats"]
            today = time.strftime("%Y-%m-%d", time.gmtime(now))
            if stats.get("day") != today:
                stats["day"] = today
                stats["msgs_today"] = 0
                stats["by_user"] = {}
            stats["msgs"] = int(stats.get("msgs") or 0) + 1
            stats["msgs_today"] = int(stats.get("msgs_today") or 0) + 1
            by_user = stats.setdefault("by_user", {})
            key = str(int(user_id))
            by_user[key] = int(by_user.get(key) or 0) + 1
            m = chat["members"].get(key)
            if m is None:
                m = _blank_member(name or "")
                chat["members"][key] = m
            m["msgs"] = int(m.get("msgs") or 0) + 1
            m["last_seen"] = now
            if name:
                m["name"] = name
            if per_msg_coins:
                m["wallet"] = int(m.get("wallet") or 0) + int(per_msg_coins)
            self._dirty = True
            return m

    def log_action(self, chat_id, actor, target, action):
        chat = self.chat(chat_id)
        with self._lock:
            chat["stats"]["actions"] = int(chat["stats"].get("actions") or 0) + 1
            chat.setdefault("actions", []).append(
                {"at": int(self.clock()), "by": actor, "target": target, "what": action})
            chat["actions"] = chat["actions"][-80:]
            self._dirty = True

    def add_ban(self, chat_id, user_id, by, reason="", until=0):
        chat = self.chat(chat_id)
        with self._lock:
            chat["bans"][str(int(user_id))] = {"by": by, "at": int(self.clock()),
                                               "reason": reason or "", "until": int(until or 0)}
            self._dirty = True

    def remove_ban(self, chat_id, user_id):
        chat = self.get_chat(chat_id)
        if not chat:
            return
        with self._lock:
            chat["bans"].pop(str(int(user_id)), None)
            self._dirty = True
