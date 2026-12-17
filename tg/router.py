# -*- coding: utf-8 -*-
"""الموجّه: بياخد تحديث تيليجرام ويقرر جومانا ترد إيه.

قاعدة الترتيب في الجروبات:
  1) تحقق الدخول (لو العضو لسه متحققش)
  2) الحماية (روابط، سبام، تكرار، أقفال) — للمشرفين استثناء
  3) الاقتصاد (كل رسالة بتحسب)
  4) الأوامر والألعاب
"""
import collections
import logging
import random
import time

from . import games as gmod
from . import persona as pmod
from . import talk as talkmod
from . import texts as T
from . import utils as U
from .api import TgError

log = logging.getLogger("tg.router")

GROUP_TYPES = ("group", "supergroup")
ADMIN_STATUSES = ("creator", "administrator")

LOCK_NAMES = {
    "روابط": None,  # بيتظبط في antilink
    "لينكات": None,
    "سبام": None,
    "تكرار": None,
    "صور": "photo",
    "فيديو": "video",
    "ملصقات": "sticker",
    "استيكر": "sticker",
    "متحركة": "gif",
    "صوت": "voice",
    "صوتيات": "audio",
    "ميديا": "media",
    "فوروارد": "forward",
    "تحويل": "forward",
    "يوزر": "username",
    "معرفات": "username",
}

LOCK_LABELS = {
    "photo": "الصور", "video": "الفيديو", "sticker": "الملصقات", "gif": "المتحركة",
    "voice": "الرسايل الصوتية", "audio": "الصوتيات", "media": "الميديا",
    "forward": "الفوروارد", "username": "اليوزرات",
}


def _norm(text):
    return U.normalize_ar(text)


class Router:
    def __init__(self, api, state, sched=None, clock=time.time, rng=None, bot_id=0,
                 bot_username="", settings_owner_only=False, owner_id=0, owner_name="",
                 ai=None):
        self.api = api
        self.state = state
        self.sched = sched
        self.clock = clock
        self.rng = rng or random.Random()
        self.bot_id = int(bot_id or 0)
        self.bot_username = (bot_username or "").lower()
        self.owner_id = int(owner_id or 0)
        self.owner_label = owner_name or "أحمد"
        self.ai = ai
        self._reply_chat = None
        self.persona = pmod.Persona(self.rng, owner_name=owner_name or "أحمد")
        self.talk = talkmod.Talk(self.rng, owner_name=owner_name or "أحمد", clock=clock)
        self.flood = {}
        self.slow = {}
        self.joins = {}
        self.recent = {}
        self.captcha = {}
        self.games = {}
        self.admin_cache = {}
        self.bot_admin_cache = {}
        self._seen = collections.deque(maxlen=2000)
        self._seen_set = set()

    # ================================================================ دخول
    def handle_update(self, update):
        if not isinstance(update, dict):
            return
        uid = update.get("update_id")
        if uid is not None:
            if uid in self._seen_set:
                return
            self._seen.append(uid)
            self._seen_set.add(uid)
            if len(self._seen) == self._seen.maxlen:
                self._seen_set = set(self._seen)
        try:
            if "message" in update:
                m = update["message"]
                chat = (m.get("chat") or {})
                who = (m.get("from") or {})
                self.on_message(m)
                log.info("تحديث chat=%s(%s) user=%s نص=%r",
                         chat.get("id"), chat.get("type"), who.get("id"),
                         (m.get("text") or m.get("caption") or "")[:40])
            elif "callback_query" in update:
                self.on_callback(update["callback_query"])
            elif "my_chat_member" in update:
                self.on_my_chat_member(update["my_chat_member"])
            elif "chat_member" in update:
                self.on_chat_member(update["chat_member"])
            elif "chat_join_request" in update:
                self.on_join_request(update["chat_join_request"])
        except TgError as exc:
            log.warning("تيليجرام رفض: %s", exc)
        except Exception:  # noqa: BLE001
            log.exception("تحديث فشل")

    # ---------------------------------------------------------------- أدوات
    def _send(self, chat_id, text, reply_to=None, buttons=None, thread=None):
        for part in U.split_message(text):
            try:
                return self.api.send_message(chat_id, part, reply_to=reply_to,
                                             buttons=buttons, thread_id=thread)
            except TgError as exc:
                log.warning("إرسال فشل (%s): %s", chat_id, exc)
                return None
        return None

    def _temp(self, chat_id, message_id, seconds=12):
        if not message_id or not self.sched:
            return
        self.sched.call_later(seconds, self.api.delete_message, chat_id, message_id)

    def _save_now(self):
        """إعدادات المشرفين تتحفظ على طول — مش مستنيين الحفظ الدوري."""
        try:
            self.state.save(force=True)
        except Exception:  # noqa: BLE001
            log.exception("حفظ فوري فشل")

    def _delete(self, chat_id, message_id):
        if message_id:
            try:
                self.api.delete_message(chat_id, message_id)
            except TgError:
                pass

    def _reply(self, msg, text, buttons=None, temp=False):
        chat_id = self._reply_chat or msg["chat"]["id"]
        sent = self._send(chat_id, text, reply_to=msg.get("message_id"), buttons=buttons)
        if temp and sent:
            self._temp(chat_id, sent.get("message_id"), 15)
        return sent

    def admin_status(self, chat_id, user_id, allow_refresh=True):
        now = self.clock()
        ts, cache = self.admin_cache.get(chat_id, (0, {}))
        stale = (now - ts) > 180
        if allow_refresh and (stale or user_id not in cache):
            if (now - ts) > 15:
                try:
                    admins = self.api.get_chat_administrators(chat_id) or []
                    cache = {}
                    for a in admins:
                        u = a.get("user") or {}
                        if u.get("id"):
                            cache[int(u["id"])] = a.get("status")
                    self.admin_cache[chat_id] = (now, cache)
                except TgError as exc:
                    log.warning("قراءة المشرفين فشلت: %s", exc)
                    self.admin_cache[chat_id] = (now, cache)
        return cache.get(int(user_id))

    def is_admin(self, chat_id, user_id):
        return self.admin_status(chat_id, user_id) in ADMIN_STATUSES

    def bot_is_admin(self, chat_id):
        now = self.clock()
        ts, value = self.bot_admin_cache.get(chat_id, (0, False))
        if now - ts < 300:
            return value
        try:
            info = self.api.get_chat_member(chat_id, self.bot_id) or {}
            value = info.get("status") in ADMIN_STATUSES
        except TgError:
            value = False
        self.bot_admin_cache[chat_id] = (now, value)
        return value

    def _member_name(self, user):
        return U.display_name(user)

    def note_owner_handle(self, sender):
        """بناخد يوزرنيم أحمد من تحديثاته نفسها، ونحدّث الوصف لو اتغيّر."""
        if not self.owner_id or int(sender.get("id") or 0) != self.owner_id:
            return
        handle = (sender.get("username") or "").strip().lstrip("@")
        if not handle or handle == (self.state.data.get("owner_handle") or ""):
            return
        self.state.data["owner_handle"] = handle
        self.state.touch()
        self.owner_label = "%s @%s" % (self.persona.owner_name, handle)
        try:
            self.api.set_my_description(
                T.PROFILE_DESCRIPTION.format(owner=self.owner_label))
        except TgError as exc:
            log.warning("تحديث الوصف اتأجل: %s", str(exc)[:120])

    # ================================================================ رسالة
    def on_message(self, msg):
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        ctype = chat.get("type") or "private"
        sender = msg.get("from") or {}
        if not chat_id or not sender or sender.get("is_bot"):
            return
        self.note_owner_handle(sender)

        # البوت نفسه اتضاف/اتشال
        if msg.get("new_chat_members"):
            self.on_new_members(msg)
            return

        if ctype == "private":
            self.on_private(msg)
            return

        if ctype not in GROUP_TYPES:
            return

        chat_title = chat.get("title") or ""
        self.state.chat(chat_id, chat_title, ctype)
        settings = self.state.settings(chat_id)
        text = msg.get("text") or msg.get("caption") or ""
        user_id = int(sender["id"])
        name = self._member_name(sender)
        is_admin = self.is_admin(chat_id, user_id)

        # 1) تحقق الدخول
        if self._captcha_gate(msg, user_id, name):
            return

        # 2) الحماية
        if not is_admin and self._protection(msg, settings, name, user_id):
            return

        # 3) الاقتصاد
        if settings.get("economy", {}).get("on", True):
            self.state.count_message(chat_id, user_id, name,
                                     settings["economy"].get("per_msg", 2))
        else:
            self.state.member(chat_id, user_id, name)

        # 3.5) تنظيف تلقائي للميديا
        self._maybe_cleanup(msg, settings, user_id, is_admin)

        # 4) الأوامر والألعاب
        if not text:
            return
        norm = _norm(text)
        if self._answer_active_game(msg, norm):
            return
        self._dispatch(msg, norm, text, settings, is_admin, name, user_id)

    # ---------------------------------------------------------------- خاص
    DM_COMMANDS = {"settings", "captcha", "captcha_off", "welcome", "welcome_off",
                   "setwelcome", "lock", "unlock", "bans", "print", "stats", "groups",
                   "mute", "unmute", "ban", "unban", "kick", "warn", "resetwarns",
                   "muteall", "unmuteall", "top", "top_active", "activity"}

    def on_private(self, msg):
        sender = msg.get("from") or {}
        name = self._member_name(sender)
        user_id = int(sender.get("id") or 0)
        text = (msg.get("text") or "").strip()
        norm = _norm(text)
        if not text or norm.startswith(("start", "بدايه", "بداية")):
            self._send(msg["chat"]["id"], T.PRIVATE_START.format(
                name=T.esc(name), owner=T.esc(self.owner_label)))
            return
        cmd, rest = self.parse(text)
        if cmd == "help":
            self._send(msg["chat"]["id"], T.HELP)
            return
        if self.owner_id and user_id == self.owner_id and cmd in self.DM_COMMANDS:
            if cmd == "groups":
                self._reply_chat = msg["chat"]["id"]
                try:
                    self.cmd_groups(msg, rest, {}, True, name, user_id)
                finally:
                    self._reply_chat = None
                return
            chat_id, rest2 = self._dm_chat(rest)
            if not chat_id:
                self._send(msg["chat"]["id"], T.owner_need_chat())
                return
            chat = self.state.chat(chat_id)
            fake = {"chat": {"id": chat_id, "type": chat.get("type") or "supergroup",
                             "title": chat.get("title") or ""},
                    "from": sender, "message_id": None}
            self._reply_chat = msg["chat"]["id"]
            try:
                self._dispatch(fake, norm, "%s %s" % (text.split()[0], rest2),
                               self.state.settings(chat_id), True, name, user_id)
            finally:
                self._reply_chat = None
            return
        if cmd in self.DM_COMMANDS and self.owner_id and user_id != self.owner_id:
            self._send(msg["chat"]["id"], T.not_owner(name))
            return
        self._send(msg["chat"]["id"], T.PRIVATE_NEED_GROUP.format(name=T.esc(name)))

    def _dm_chat(self, rest):
        """رقم الجروب من آخر الأمر: الاعدادات -1001234567890"""
        parts = (rest or "").split()
        for i in range(len(parts) - 1, -1, -1):
            token = parts[i].lstrip("#")
            if token.lstrip("-").isdigit() and len(token.lstrip("-")) >= 6:
                rest2 = " ".join(parts[:i] + parts[i + 1:]).strip()
                return int(token), rest2
        return None, rest

    # ---------------------------------------------------------------- انضمام
    def on_my_chat_member(self, upd):
        chat = upd.get("chat") or {}
        new = (upd.get("new_chat_member") or {}).get("status")
        if chat.get("type") not in GROUP_TYPES:
            return
        log.info("جومانا اتضافت/اتغيرت في chat=%s (%s) status=%s",
                 chat.get("id"), chat.get("title"), new)
        if new in ("member", "administrator"):
            self.state.chat(chat["id"], chat.get("title") or "", chat.get("type"))
            self.admin_cache.pop(chat["id"], None)
            self.bot_admin_cache.pop(chat["id"], None)
            self._save_now()
            self._send(chat["id"], T.GROUP_ADDED)
        elif new in ("left", "kicked"):
            self.admin_cache.pop(chat["id"], None)
            self.bot_admin_cache.pop(chat["id"], None)

    def on_chat_member(self, upd):
        """إشعار لما مشرف يسيب الجروب أو يرجع."""
        chat = upd.get("chat") or {}
        if chat.get("type") not in GROUP_TYPES:
            return
        old = (upd.get("old_chat_member") or {}).get("status")
        new = (upd.get("new_chat_member") or {}).get("status")
        user = (upd.get("new_chat_member") or {}).get("user") or {}
        if not user.get("id") or user.get("id") == self.bot_id:
            return
        settings = self.state.settings(chat["id"])
        if not settings.get("admin_leave", {}).get("on"):
            return
        name = self._member_name(user)
        if old in ADMIN_STATUSES and new in ("left", "kicked"):
            self._send(chat["id"], T.admin_left(name))
            self.admin_cache.pop(chat["id"], None)
        elif old in ("left", "kicked", "member") and new in ADMIN_STATUSES:
            self._send(chat["id"], T.admin_back(name))
            self.admin_cache.pop(chat["id"], None)

    def on_join_request(self, req):
        chat = req.get("chat") or {}
        if chat.get("type") in GROUP_TYPES:
            self.state.chat(chat["id"], chat.get("title") or "", chat.get("type"))

    def on_new_members(self, msg):
        chat = msg["chat"]
        chat_id = chat["id"]
        if chat.get("type") not in GROUP_TYPES:
            return
        self.state.chat(chat_id, chat.get("title") or "", chat.get("type"))
        log.info("أعضاء جدد في chat=%s: %s", chat_id,
                 [u.get("id") for u in (msg.get("new_chat_members") or [])])
        settings = self.state.settings(chat_id)
        for user in msg.get("new_chat_members") or []:
            if user.get("is_bot"):
                continue
            uid = int(user["id"])
            name = self._member_name(user)
            member = self.state.member(chat_id, uid, name)
            member["join_ts"] = int(self.clock())
            chat_state = self.state.chat(chat_id)
            chat_state["stats"]["joins"] = int(chat_state["stats"].get("joins") or 0) + 1
            self.state.touch()

            # ترحيب
            if settings.get("welcome", {}).get("on", True):
                template = (settings["welcome"].get("text") or T.WELCOME_DEFAULT)
                try:
                    body = template.format(name=T.user_link(uid, name),
                                           group=T.esc(chat.get("title") or ""),
                                           id=uid)
                except (KeyError, IndexError, ValueError):
                    body = T.WELCOME_DEFAULT.format(name=T.user_link(uid, name))
                self._send(chat_id, body)

            # رصد موجة دخول
            raid = settings.get("antiraid") or {}
            if raid.get("on", True):
                window = int(raid.get("window") or 120)
                limit = int(raid.get("joins") or 6)
                now = self.clock()
                stamps = [t for t in self.joins.get(chat_id, []) if now - t <= window]
                stamps.append(now)
                self.joins[chat_id] = stamps
                if len(stamps) >= limit:
                    self.joins[chat_id] = []
                    self._send(chat_id, T.raid_alert(len(stamps), window))
                    try:
                        self.api.restrict_member(chat_id, uid, can_send=False)
                    except TgError:
                        pass
                    continue

            # تحقق
            cap = settings.get("captcha", {})
            if cap.get("on") and self.bot_is_admin(chat_id):
                self._start_captcha(chat_id, uid, name, cap)

    # ---------------------------------------------------------------- تحقق
    def _start_captcha(self, chat_id, uid, name, cap):
        mode = cap.get("mode", "button")
        pending = self.captcha.setdefault(chat_id, {})
        answer = None
        buttons = None
        if mode == "math":
            a = self.rng.randint(2, 9)
            b = self.rng.randint(2, 9)
            answer = a + b
            text = T.captcha_math(name, a, b, "+")
        else:
            text = T.captcha_prompt(name)
            buttons = [[{"text": "أنا هنا ✅", "callback_data": "cap:%d:ok" % uid}]]
        try:
            self.api.restrict_member(chat_id, uid, can_send=False)
        except TgError as exc:
            log.warning("مش قادر أقيد العضو الجديد: %s", exc)
        sent = self._send(chat_id, text, buttons=buttons)
        pending[str(uid)] = {
            "name": name, "answer": answer, "msg": (sent or {}).get("message_id"),
            "deadline": self.clock() + int(cap.get("timeout") or 180),
        }
        if self.sched:
            self.sched.call_later(int(cap.get("timeout") or 180),
                                  self._captcha_timeout, chat_id, uid)

    def _captcha_clear(self, chat_id, uid):
        self.captcha.get(chat_id, {}).pop(str(uid), None)

    def _captcha_gate(self, msg, uid, name):
        pending = self.captcha.get(msg["chat"]["id"], {})
        item = pending.get(str(uid))
        if not item:
            return False
        text = (msg.get("text") or "").strip()
        self._delete(msg["chat"]["id"], msg.get("message_id"))
        if item.get("answer") is None:
            return True
        if U.to_int(text, -1) == item["answer"]:
            self._captcha_pass(msg["chat"]["id"], uid, name, item)
        else:
            self._send(msg["chat"]["id"], T.captcha_failed(name))
        return True

    def _captcha_pass(self, chat_id, uid, name, item=None):
        self._captcha_clear(chat_id, uid)
        try:
            self.api.restrict_member(chat_id, uid, can_send=True)
        except TgError:
            pass
        msg_id = (item or {}).get("msg")
        if msg_id:
            self._delete(chat_id, msg_id)
        self._send(chat_id, T.captcha_ok(name))

    def _captcha_timeout(self, chat_id, uid):
        item = self.captcha.get(chat_id, {}).get(str(uid))
        if not item:
            return
        if self.clock() < item.get("deadline", 0) - 2:
            return
        settings = self.state.settings(chat_id)
        action = settings.get("captcha", {}).get("action", "kick")
        self._captcha_clear(chat_id, uid)
        name = item.get("name") or "العضو"
        if item.get("msg"):
            self._delete(chat_id, item["msg"])
        if action == "kick":
            try:
                self.api.ban_member(chat_id, uid)
                self.api.unban_member(chat_id, uid)
            except TgError:
                pass
            self._send(chat_id, "مردّتش على التحقق يا %s، فشلت العملية 👋" % T.esc(name))
        else:
            self._send(chat_id, T.captcha_timeout(name))

    def _maybe_cleanup(self, msg, settings, user_id, is_admin):
        cfg = settings.get("cleanup") or {}
        if not cfg.get("on") or is_admin:
            return
        if int(user_id) in [int(x) for x in (cfg.get("exempt") or [])]:
            return
        has_media = any(msg.get(k) for k in ("photo", "video", "animation", "document",
                                             "sticker", "voice", "audio", "video_note"))
        if not has_media:
            return
        minutes = int(cfg.get("minutes") or 60)
        self._temp(msg["chat"]["id"], msg.get("message_id"), minutes * 60)

    # ---------------------------------------------------------------- حماية
    def _protection(self, msg, settings, name, user_id):
        chat_id = msg["chat"]["id"]
        text = msg.get("text") or msg.get("caption") or ""
        if not self.bot_is_admin(chat_id):
            return False

        locks = settings.get("locks", {})
        violation = self._lock_violation(msg, text, locks)
        if violation:
            self._delete(chat_id, msg.get("message_id"))
            sent = self._send(chat_id, "%s، %s مقفولة هنا 🙏" % (T.esc(name), violation))
            if sent:
                self._temp(chat_id, sent.get("message_id"), 12)
            return True

        if settings.get("antilink", {}).get("on", True):
            allow = settings["antilink"].get("allow") or []
            for link in U.find_links(text):
                low = link.lower()
                if any(a and a.lower() in low for a in allow):
                    continue
                self._delete(chat_id, msg.get("message_id"))
                sent = self._send(chat_id, T.link_deleted(name))
                if sent:
                    self._temp(chat_id, sent.get("message_id"), 12)
                return True

        if settings.get("antiforward", {}).get("on", True):
            if msg.get("forward_origin") or msg.get("forward_from") or msg.get("forward_from_chat"):
                self._delete(chat_id, msg.get("message_id"))
                return True

        if settings.get("antispam", {}).get("on", True):
            spam = settings["antispam"]
            limit = int(spam.get("emoji_limit") or 14)
            if U.count_emojis(text) > limit:
                self._delete(chat_id, msg.get("message_id"))
                sent = self._send(chat_id, T.spam_deleted(name))
                if sent:
                    self._temp(chat_id, sent.get("message_id"), 12)
                return True
            if text and self._is_repeat(chat_id, user_id, text, spam):
                self._delete(chat_id, msg.get("message_id"))
                sent = self._send(chat_id, T.spam_deleted(name))
                if sent:
                    self._temp(chat_id, sent.get("message_id"), 12)
                return True

        slow = settings.get("slowmode") or {}
        if slow.get("on"):
            seconds = int(slow.get("seconds") or 10)
            key = (chat_id, user_id)
            last = self.slow.get(key)
            now = self.clock()
            if last is not None and now - last < seconds:
                self._delete(chat_id, msg.get("message_id"))
                sent = self._send(chat_id, T.slowmode_hit(name, seconds))
                if sent:
                    self._temp(chat_id, sent.get("message_id"), 8)
                return True
            self.slow[key] = now

        flood = settings.get("antiflood", {})
        if flood.get("on", True):
            if self._flood_hit(chat_id, user_id, flood):
                mute_for = int(flood.get("mute_for") or 300)
                try:
                    self.api.restrict_member(chat_id, user_id,
                                             until_date=int(self.clock()) + mute_for,
                                             can_send=False)
                    self._send(chat_id, T.flood_muted(name, mute_for))
                except TgError:
                    pass
                self.state.log_action(chat_id, 0, user_id, "flood_mute")
                return True
        return False

    @staticmethod
    def _lock_violation(msg, text, locks):
        if locks.get("photo") and msg.get("photo"):
            return LOCK_LABELS["photo"]
        if locks.get("video") and (msg.get("video") or msg.get("video_note")):
            return LOCK_LABELS["video"]
        if locks.get("sticker") and msg.get("sticker"):
            return LOCK_LABELS["sticker"]
        if locks.get("gif") and msg.get("animation"):
            return LOCK_LABELS["gif"]
        if locks.get("voice") and msg.get("voice"):
            return LOCK_LABELS["voice"]
        if locks.get("audio") and msg.get("audio"):
            return LOCK_LABELS["audio"]
        if locks.get("media") and (msg.get("photo") or msg.get("video") or msg.get("animation")
                                   or msg.get("document")):
            return LOCK_LABELS["media"]
        if locks.get("username") and U.find_usernames(text):
            return LOCK_LABELS["username"]
        return None

    def _is_repeat(self, chat_id, user_id, text, spam):
        now = self.clock()
        span = int(spam.get("span") or 45)
        need = int(spam.get("repeat") or 3)
        norm = _norm(text)
        if len(norm) < 4:
            return False
        key = (chat_id, user_id)
        items = [x for x in self.recent.get(key, []) if now - x[1] <= span]
        items.append((norm, now))
        self.recent[key] = items[-12:]
        return sum(1 for t, _ in items if t == norm) >= need

    def _flood_hit(self, chat_id, user_id, flood):
        now = self.clock()
        window = int(flood.get("window") or 12)
        limit = int(flood.get("limit") or 7)
        key = (chat_id, user_id)
        stamps = [t for t in self.flood.get(key, []) if now - t <= window]
        stamps.append(now)
        self.flood[key] = stamps[-40:]
        if len(stamps) > limit:
            self.flood[key] = []
            return True
        return False

    # ---------------------------------------------------------------- أوامر
    ALIASES = [
        ("help", ("help", "start", "مساعده", "مساعدة", "اوامر", "الاوامر", "اوامري")),
        ("name", ("جومانا", "جوجو", "jumana", "jojo", "يا جومانا", "يا جوجو")),
        ("settings", ("الاعدادات", "اعدادات", "settings")),
        ("slowmode", ("وضع بطيء", "الوضع البطيء", "slowmode")),
        ("cleanup", ("تنظيف تلقائي", "التنظيف التلقائي", "cleanup")),
        ("cleanup_off", ("ايقاف التنظيف", "الغاء التنظيف", "cleanup off")),
        ("exempt", ("استثناء", "استثني", "exempt")),
        ("exempts", ("الاستثناءات", "المستثنيين", "exempts")),
        ("exempt_clear", ("مسح الاستثناءات", "الغاء الاستثناءات")),
        ("slowmode_off", ("ايقاف الوضع البطيء", "الغاء الوضع البطيء", "slowmode off")),
        ("adminleave", ("تفعيل مغادرة المشرفين", "مغادرة المشرفين")),
        ("adminleave_off", ("تعطيل مغادرة المشرفين", "الغاء مغادرة المشرفين")),
        ("backup", ("رفع اساسي", "تنزيل اساسي", "الاساسي")),
        ("copysettings", ("نسخ الاعدادات", "نسخ اعدادات")),
        ("rank", ("رتبتي", "مستواي", "المستوى", "rank")),
        ("ranks", ("الرتب", "ترتيب الرتب", "ranks")),
        ("price", ("سعر الدولار", "سعر", "الاسعار", "اسعار العملات", "price")),
        ("link", ("رابط الجروب", "لينك الجروب", "link")),
        ("groups", ("الجروبات", "جروباتي", "groups")),
        ("mute", ("كتم", "اسكت", "mute")),
        ("unmute", ("فك الكتم", "فك كتم", "unmute")),
        ("ban", ("حظر", "ban")),
        ("unban", ("فك الحظر", "فك حظر", "unban")),
        ("kick", ("طرد", "kick")),
        ("warn", ("تحذير", "انذار", "إنذار", "warn")),
        ("resetwarns", ("مسح التحذيرات", "resetwarns")),
        ("muteall", ("كتم الجميع", "muteall")),
        ("unmuteall", ("فك كتم الجميع", "unmuteall")),
        ("lock", ("قفل", "lock")),
        ("unlock", ("فتح", "unlock")),
        ("captcha", ("التحقق", "تفعيل التحقق", "captcha")),
        ("captcha_off", ("الغاء التحقق", "الغاء تحقق", "ايقاف التحقق", "captcha off")),
        ("welcome", ("الترحيب", "تفعيل الترحيب", "welcome")),
        ("welcome_off", ("الغاء الترحيب", "ايقاف الترحيب", "welcome off")),
        ("setwelcome", ("رسالة الترحيب", "setwelcome")),
        ("print", ("برنت", "print")),
        ("bans", ("المحظورين", "قايمة الحظر", "bans")),
        ("wallet", ("رصيدي", "محفظتي", "فلوسي", "رصيد", "wallet")),
        ("salary", ("راتبي", "راتب", "salary")),
        ("deposit", ("ايداع", "إيداع", "deposit", "اودع")),
        ("withdraw", ("سحب", "withdraw", "اسحب")),
        ("transfer", ("تحويل", "transfer", "احول")),
        ("rob", ("سرقه", "سرقة", "اسرق", "rob")),
        ("top", ("توب", "top", "الاغنياء")),
        ("top_active", ("توب تفاعل", "top active")),
        ("whisper", ("همسه", "همسة", "whisper")),
        ("rps", ("حجر ورقه مقص", "حجر ورقة مقص", "حجر ورقه", "rps")),
        ("xo", ("اكس او", "إكس أو", "xo")),
        ("riddle", ("فزوره", "فزورة", "فزازير", "riddle")),
        ("emoji", ("ايموجي", "إيموجي", "emoji")),
        ("quiz", ("سؤال", "سوال", "quiz")),
        ("guess", ("خمن", "guess")),
        ("stats", ("احصائيات", "احصاءات", "stats")),
        ("activity", ("تفاعل", "activity")),
        ("id", ("ايدي", "id", "ايدى")),
        ("prayer", ("مواقيت", "اذان", "أذان", "مواعيد الصلاه", "prayer")),
        ("weather", ("طقس", "weather")),
    ]

    def parse(self, text):
        """بيرجع (الأمر، باقي النص) من غير / ومن غير @اسم_البوت."""
        raw = (text or "").strip()
        if raw.startswith("/"):
            raw = raw[1:]
            head, _, rest = raw.partition(" ")
            head = head.split("@")[0]
            raw = (head + " " + rest).strip()
        norm = _norm(raw)
        if not norm:
            return None, ""
        best = None
        for cmd, aliases in self.ALIASES:
            for alias in aliases:
                a = _norm(alias)
                if norm == a:
                    if best is None or len(a) > best[1]:
                        best = (cmd, len(a), "")
                elif norm.startswith(a + " "):
                    if best is None or len(a) > best[1]:
                        best = (cmd, len(a), raw[len(alias):].strip())
        if not best:
            return None, ""
        return best[0], best[2]

    def _dispatch(self, msg, norm, text, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        cmd, rest = self.parse(text)
        if not cmd:
            self._maybe_intent(msg, norm, settings, is_admin, name, user_id)
            return
        handler = getattr(self, "cmd_" + cmd, None)
        if handler is None:
            return
        owner_only = bool(settings.get("owner_only"))
        chat = self.state.chat(chat_id)
        owner_id = int(chat.get("owner") or 0)
        if user_id == self.owner_id or user_id == int(chat.get("backup_owner") or 0):
            is_admin = True
        admin_cmds = {"mute", "unmute", "ban", "unban", "kick", "warn", "resetwarns",
                      "muteall", "unmuteall", "lock", "unlock", "captcha", "captcha_off",
                      "welcome", "welcome_off", "setwelcome", "print", "bans", "settings",
                      "slowmode", "slowmode_off", "adminleave", "adminleave_off",
                      "backup", "copysettings", "cleanup", "cleanup_off", "exempt",
                      "exempts", "exempt_clear"}
        if cmd in admin_cmds and self.owner_id:
            if user_id != self.owner_id:
                self._reply(msg, T.not_owner(name), temp=True)
                return
            is_admin = True
        elif cmd in admin_cmds and not is_admin:
            self._reply(msg, T.not_admin(name), temp=True)
            return
        if cmd in admin_cmds and owner_only and owner_id and user_id != owner_id:
            self._reply(msg, T.not_admin_owner(), temp=True)
            return
        if cmd in admin_cmds and not owner_id:
            chat["owner"] = user_id
            self.state.touch()
            self._save_now()
        try:
            handler(msg, rest, settings, is_admin, name, user_id)
            if cmd in admin_cmds:
                self._save_now()
        except TgError as exc:
            log.warning("أمر %s فشل: %s", cmd, exc)
            self._reply(msg, T.bot_not_admin(), temp=True)
        except Exception:  # noqa: BLE001
            log.exception("أمر %s وقع", cmd)
            self._reply(msg, T.err_generic(), temp=True)

    def _maybe_intent(self, msg, norm, settings, is_admin, name, user_id):
        """طبقة الكلام: نيات شائعة، ردود متنوعة، تهدئة، وسكوت لما الكلام مش ليها."""
        chat_id = msg["chat"]["id"]
        if pmod.match_intent(norm) == "money":
            self.cmd_wallet(msg, "", settings, is_admin, name, user_id)
            return
        text = msg.get("text") or ""
        mentioned = bool(self.bot_username and ("@" + self.bot_username) in text.lower())
        line = self.talk.consider(msg, norm, T.esc(name), user_id, chat_id,
                                  mentioned=mentioned)
        if line:
            self._reply(msg, line)
            return
        if self._aimed_at_her(msg, norm, mentioned):
            reply = self._ai_reply(msg, name)
            if reply:
                self._reply(msg, reply)

    AI_NAME_WORDS = ("جومانا", "جوجو", "jumana", "juju")

    def _aimed_at_her(self, msg, norm, mentioned=False):
        """الكلام ليها؟ منشن، أو رد على رسالة منها، أو اسمها في الكلام."""
        if mentioned:
            return True
        reply_from = (msg.get("reply_to_message") or {}).get("from") or {}
        if self.bot_id and int(reply_from.get("id") or 0) == self.bot_id:
            return True
        return any(w in norm for w in self.AI_NAME_WORDS)

    def _ai_reply(self, msg, name):
        """الـAI بس لما القواعد متعرفش ترد. أي فشل = سكوت، مش خطأ."""
        if not self.ai or not self.ai.enabled():
            return None
        text = (msg.get("text") or msg.get("caption") or "").strip()
        if not text or text.startswith("/"):
            return None
        try:
            out = self.ai.ask(text, name=name, owner=self.persona.owner_credit)
        except Exception:  # noqa: BLE001
            log.exception("الـAI وقع")
            return None
        if not out:
            return None
        return T.esc(out.strip()[:400])

    # ---------------------------------------------------------------- أدوات أوامر
    def _target(self, msg, rest):
        """بيرجع (user_id, name, rest_without_target) أو (None, None, rest)."""
        reply = msg.get("reply_to_message") or {}
        reply_from = reply.get("from") or {}
        if reply_from.get("id"):
            return int(reply_from["id"]), self._member_name(reply_from), rest
        for ent in (msg.get("entities") or []) + (msg.get("caption_entities") or []):
            if ent.get("type") == "text_mention" and (ent.get("user") or {}).get("id"):
                user = ent["user"]
                return int(user["id"]), self._member_name(user), rest
        return None, None, rest

    def _guard_target(self, msg, target_id, is_admin):
        if target_id == self.bot_id:
            return "مش هعمل كده في نفسي 😅"
        if target_id == (msg.get("from") or {}).get("id"):
            return T.cant_do_to_self()
        if self.is_admin(msg["chat"]["id"], target_id):
            return T.cant_do_to_admin()
        return None

    def _duration_from(self, rest, default=None):
        seconds = U.parse_duration(rest, default_unit="د")
        return seconds

    # ================================================================ أوامر: عام
    def cmd_help(self, msg, rest, settings, is_admin, name, user_id):
        self._reply(msg, T.HELP)

    def cmd_name(self, msg, rest, settings, is_admin, name, user_id):
        """لما حد ينادي عليها باسمها: تعارف مرة واحدة، وبعدها رد متنوع."""
        chat_id = msg["chat"]["id"]
        self.state.member(chat_id, user_id, name)
        self._reply(msg, self.persona.pick("name", chat_id, user_id, T.esc(name),
                                           now=self.clock()))

    def cmd_slowmode(self, msg, rest, settings, is_admin, name, user_id):
        seconds = U.parse_duration(rest, default_unit="ث") if (rest or "").strip() else 10
        seconds = max(3, min(int(seconds or 10), 3600))
        settings.setdefault("slowmode", {})["on"] = True
        settings["slowmode"]["seconds"] = seconds
        self.state.touch()
        self._reply(msg, T.slowmode_on(seconds))

    def cmd_slowmode_off(self, msg, rest, settings, is_admin, name, user_id):
        settings.setdefault("slowmode", {})["on"] = False
        self.state.touch()
        self._reply(msg, T.slowmode_off())

    def cmd_adminleave(self, msg, rest, settings, is_admin, name, user_id):
        settings.setdefault("admin_leave", {})["on"] = True
        self.state.touch()
        self._reply(msg, "هعمّلك إشعار لو أي مشرف ساب الجروب ✅")

    def cmd_adminleave_off(self, msg, rest, settings, is_admin, name, user_id):
        settings.setdefault("admin_leave", {})["on"] = False
        self.state.touch()
        self._reply(msg, "قفلت إشعار مغادرة المشرفين ❌")

    def cmd_backup(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        chat = self.state.chat(chat_id)
        target_id, target_name, _ = self._target(msg, rest)
        if _norm(rest).startswith("تنزيل"):
            chat["backup_owner"] = 0
            self.state.touch()
            self._reply(msg, "شلت المالك الاحتياطي ✅")
            return
        if not target_id:
            current = chat.get("backup_owner") or 0
            self._reply(msg, ("المالك الاحتياطي: <code>%s</code>" % current) if current
                        else "مفيش مالك احتياطي. رد على رسالة العضو واكتب <code>رفع اساسي</code>.")
            return
        chat["backup_owner"] = int(target_id)
        self.state.touch()
        self._reply(msg, "رفعت %s مالك احتياطي ✅ يقدر يستخدم أوامر الإدارة." % T.esc(target_name))

    def cmd_copysettings(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        source_id, _ = self._dm_chat(rest)
        if not source_id:
            self._reply(msg, "اكتب رقم الجروب اللي هنسخ منه: <code>نسخ الاعدادات -1001234567890</code>")
            return
        source = self.state.get_chat(source_id)
        if not source:
            self._reply(msg, "مش لاقية الجروب ده عندي 🤔")
            return
        import copy as _copy
        self.state.chat(chat_id)["settings"] = _copy.deepcopy(source["settings"])
        self.state.touch()
        self._reply(msg, "نسخت إعدادات %s هنا ✅" % T.esc(source.get("title") or source_id))

    def cmd_cleanup(self, msg, rest, settings, is_admin, name, user_id):
        minutes = U.to_int(rest, 60) or 60
        minutes = max(1, min(minutes, 1440))
        settings.setdefault("cleanup", {})["on"] = True
        settings["cleanup"]["minutes"] = minutes
        self.state.touch()
        self._reply(msg, T.cleanup_on(minutes))

    def cmd_cleanup_off(self, msg, rest, settings, is_admin, name, user_id):
        settings.setdefault("cleanup", {})["on"] = False
        self.state.touch()
        self._reply(msg, T.cleanup_off())

    def cmd_exempt(self, msg, rest, settings, is_admin, name, user_id):
        target_id, target_name, _ = self._target(msg, rest)
        if not target_id:
            self._reply(msg, "رد على رسالة العضو واكتب <code>استثناء</code>", temp=True)
            return
        rows = settings.setdefault("cleanup", {}).setdefault("exempt", [])
        if int(target_id) not in rows:
            rows.append(int(target_id))
        self.state.touch()
        self._reply(msg, T.exempt_added(target_name))

    def cmd_exempts(self, msg, rest, settings, is_admin, name, user_id):
        chat = self.state.chat(msg["chat"]["id"])
        rows = []
        for uid in (settings.get("cleanup", {}).get("exempt") or []):
            member = (chat.get("members") or {}).get(str(uid)) or {}
            rows.append(member.get("name") or str(uid))
        self._reply(msg, T.exempt_list(rows))

    def cmd_exempt_clear(self, msg, rest, settings, is_admin, name, user_id):
        settings.setdefault("cleanup", {})["exempt"] = []
        self.state.touch()
        self._reply(msg, "مسحت كل الاستثناءات ✅")

    def cmd_rank(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, _ = self._target(msg, rest)
        if not target_id:
            target_id, target_name = user_id, name
        member = self.state.member(chat_id, target_id, target_name)
        points = int(member.get("points") or 0)
        level = points // 10 + 1
        need = level * 10
        got = points % 10
        bar = "▰" * got + "▱" * (10 - got)
        self._reply(msg, T.rank_line(target_name, level, points, member.get("msgs", 0),
                                     need, bar))

    def cmd_ranks(self, msg, rest, settings, is_admin, name, user_id):
        chat = self.state.chat(msg["chat"]["id"])
        rows = []
        for uid, m in (chat.get("members") or {}).items():
            pts = int(m.get("points") or 0)
            if pts > 0:
                rows.append((m.get("name") or uid, pts))
        rows.sort(key=lambda x: -x[1])
        self._reply(msg, T.top_list("أعلى الرتب", rows[:10]))

    def cmd_price(self, msg, rest, settings, is_admin, name, user_id):
        try:
            from . import extras
            data = extras.currency("USD")
        except Exception:  # noqa: BLE001
            self._reply(msg, "مش قادرة أجيب الأسعار دلوقتي، جرب بعد شوية 🙏")
            return
        if not data.get("egp"):
            self._reply(msg, "مش لاقية الأسعار دلوقتي 🙏")
            return
        self._reply(msg, T.price_line("USD", data.get("egp"), data.get("sar"),
                                      data.get("aed"), data.get("updated") or ""))

    def cmd_link(self, msg, rest, settings, is_admin, name, user_id):
        try:
            link = self.api.export_invite_link(msg["chat"]["id"])
        except TgError:
            self._reply(msg, T.bot_not_admin())
            return
        if not link:
            self._reply(msg, T.err_generic())
            return
        self._reply(msg, T.invite_link(link))

    def cmd_groups(self, msg, rest, settings, is_admin, name, user_id):
        chats = self.state.chats()
        if not chats:
            self._reply(msg, T.owner_groups_empty())
            return
        lines = ["<b>جروبات جومانا (%d)</b> 👇" % len(chats)]
        for chat in sorted(chats, key=lambda c: -(c.get("stats", {}).get("msgs") or 0))[:25]:
            lines.append("• %s — <code>%s</code>" % (T.esc(chat.get("title") or "بدون اسم"),
                                                      chat.get("id")))
        self._reply(msg, "\n".join(lines))

    def cmd_settings(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        chat = self.state.chat(chat_id)
        s = chat["settings"]
        lines = ["<b>إعدادات %s</b> ⚙️" % T.esc(chat.get("title") or "الجروب")]
        lines.append("الترحيب: %s" % ("مفتوح ✅" if s["welcome"].get("on") else "مقفول ❌"))
        lines.append("التحقق: %s (%s)" % ("مفتوح ✅" if s["captcha"].get("on") else "مقفول ❌",
                                          "زرار" if s["captcha"].get("mode") != "math" else "مسألة"))
        lines.append("مانع الروابط: %s" % ("مفتوح ✅" if s["antilink"].get("on") else "مقفول ❌"))
        lines.append("مانع التكرار: %s" % ("مفتوح ✅" if s["antispam"].get("on") else "مقفول ❌"))
        lines.append("مانع الفلود: %s (حد %d في %d ثانية)" % (
            "مفتوح ✅" if s["antiflood"].get("on") else "مقفول ❌",
            int(s["antiflood"].get("limit") or 7), int(s["antiflood"].get("window") or 12)))
        lines.append("مانع الفوروارد: %s" % ("مفتوح ✅" if s["antiforward"].get("on") else "مقفول ❌"))
        on_locks = [LOCK_LABELS.get(k, k) for k, v in (s.get("locks") or {}).items()
                    if v and k in LOCK_LABELS]
        lines.append("أقفال: %s" % ("، ".join(on_locks) if on_locks else "مفيش"))
        lines.append("الاقتصاد: %s" % ("شغال ✅" if s["economy"].get("on", True) else "مقفول ❌"))
        lines.append("صاحب الجروب: %s" % (("<code>%d</code>" % chat["owner"]) if chat.get("owner") else "لسه محدش"))
        self._reply(msg, "\n".join(lines))

    def cmd_id(self, msg, rest, settings, is_admin, name, user_id):
        chat = msg["chat"]
        self._reply(msg, "رقمك: <code>%d</code>\nرقم الجروب: <code>%d</code>"
                    % (int(user_id), int(chat["id"])))

    def cmd_stats(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        chat = self.state.chat(chat_id)
        stats = chat["stats"]
        try:
            members = self.api.get_chat_member_count(chat_id)
        except TgError:
            members = len(chat.get("members") or {})
        try:
            admins = len(self.api.get_chat_administrators(chat_id) or [])
        except TgError:
            admins = 0
        self._reply(msg, T.stats_block(chat.get("title") or "الجروب", members,
                                       stats.get("msgs_today", 0), stats.get("msgs", 0),
                                       stats.get("joins", 0), stats.get("games", 0), admins))

    def cmd_activity(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, _ = self._target(msg, rest)
        if not target_id:
            target_id, target_name = user_id, name
        m = self.state.get_member(chat_id, target_id) or {}
        self._reply(msg, T.activity_block(target_name or "عضو", m.get("msgs", 0),
                                          m.get("wins", 0), m.get("points", 0),
                                          m.get("wallet", 0), m.get("bank", 0),
                                          m.get("warns", 0)))

    def cmd_prayer(self, msg, rest, settings, is_admin, name, user_id):
        city = (rest or "القاهرة").strip()
        country = "Egypt"
        if city in ("القاهره", "القاهرة", "cairo"):
            city, country = "Cairo", "Egypt"
        elif city in ("الاسكندريه", "الإسكندرية", "اسكندرية", "alexandria"):
            city, country = "Alexandria", "Egypt"
        elif city in ("الجيزه", "الجيزة", "giza"):
            city, country = "Giza", "Egypt"
        try:
            from . import extras
            data = extras.prayer_times(city, country)
        except Exception:  # noqa: BLE001
            self._reply(msg, "مش قادرة أجيب المواقيت دلوقتي، جرب بعد شوية 🙏")
            return
        if not data.get("times"):
            self._reply(msg, "مش لاقية المدينة دي 🙏 اكتب مثلاً: مواقيت القاهرة")
            return
        lines = ["<b>مواقيت الصلاة — %s</b> 🕌" % T.esc(city)]
        if data.get("hijri"):
            lines.append(T.esc(data["hijri"]))
        for label, value in data["times"]:
            lines.append("• %s: <b>%s</b>" % (label, value))
        self._reply(msg, "\n".join(lines))

    def cmd_weather(self, msg, rest, settings, is_admin, name, user_id):
        city = (rest or "القاهرة").strip()
        lookup = {"القاهرة": "Cairo", "القاهره": "Cairo", "الاسكندرية": "Alexandria",
                  "الاسكندريه": "Alexandria", "الجيزة": "Giza", "الجيزه": "Giza",
                  "اسوان": "Aswan", "أسوان": "Aswan", "الاقصر": "Luxor",
                  "الأقصر": "Luxor", "طنطا": "Tanta", "المنصورة": "Mansoura",
                  "اسيوط": "Asyut", "أسيوط": "Asyut", "بورسعيد": "Port Said",
                  "السويس": "Suez", "الاسماعيلية": "Ismailia"}
        query = lookup.get(city, city)
        try:
            from . import extras
            data = extras.weather(query)
        except Exception:  # noqa: BLE001
            self._reply(msg, "خدمة الجو مش راضية ترد دلوقتي، جرب بعد شوية 🙏")
            return
        if not data.get("temp"):
            self._reply(msg, "مش لاقية المدينة دي 🙏 اكتب مثلاً: طقس القاهرة")
            return
        self._reply(msg, "<b>الجو في %s</b> 🌤\n%s\nالحرارة: <b>%s°</b> "
                         "(بتحس بـ %s°)\nالرطوبة: %s%%\nالرياح: %s كم/س"
                    % (T.esc(city), T.esc(data.get("desc") or ""), data.get("temp"),
                       data.get("feels"), data.get("humidity"), data.get("wind")))

    # ================================================================ أوامر: إدارة
    def cmd_mute(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, after = self._target(msg, rest)
        if not target_id:
            self._reply(msg, T.need_reply(), temp=True)
            return
        guard = self._guard_target(msg, target_id, is_admin)
        if guard:
            self._reply(msg, guard, temp=True)
            return
        seconds = self._duration_from(after)
        until = int(self.clock()) + seconds if seconds else None
        self.api.restrict_member(chat_id, target_id, until_date=until, can_send=False)
        member = self.state.member(chat_id, target_id, target_name)
        member["mute_until"] = until or 0
        self.state.log_action(chat_id, user_id, target_id, "mute")
        self._reply(msg, T.muted(target_name, T.fmt_duration(seconds)) if seconds
                    else T.muted_forever(target_name))

    def cmd_unmute(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, _ = self._target(msg, rest)
        if not target_id:
            self._reply(msg, T.need_reply(), temp=True)
            return
        self.api.restrict_member(chat_id, target_id, can_send=True)
        member = self.state.member(chat_id, target_id, target_name)
        member["mute_until"] = 0
        self.state.log_action(chat_id, user_id, target_id, "unmute")
        self._reply(msg, T.unmuted(target_name))

    def cmd_ban(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, after = self._target(msg, rest)
        if not target_id:
            self._reply(msg, T.need_reply(), temp=True)
            return
        guard = self._guard_target(msg, target_id, is_admin)
        if guard:
            self._reply(msg, guard, temp=True)
            return
        seconds = self._duration_from(after)
        until = int(self.clock()) + seconds if seconds else None
        self.api.ban_member(chat_id, target_id, until_date=until)
        self.state.add_ban(chat_id, target_id, user_id, after or "", until or 0)
        self.state.log_action(chat_id, user_id, target_id, "ban")
        self._reply(msg, T.banned(target_name, T.fmt_duration(seconds) if seconds else None))

    def cmd_unban(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, _ = self._target(msg, rest)
        if not target_id:
            self._reply(msg, T.need_reply(), temp=True)
            return
        self.api.unban_member(chat_id, target_id)
        self.state.remove_ban(chat_id, target_id)
        self.state.log_action(chat_id, user_id, target_id, "unban")
        self._reply(msg, T.unbanned(target_name))

    def cmd_kick(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, _ = self._target(msg, rest)
        if not target_id:
            self._reply(msg, T.need_reply(), temp=True)
            return
        guard = self._guard_target(msg, target_id, is_admin)
        if guard:
            self._reply(msg, guard, temp=True)
            return
        self.api.ban_member(chat_id, target_id)
        self.api.unban_member(chat_id, target_id)
        self.state.log_action(chat_id, user_id, target_id, "kick")
        self._reply(msg, T.kicked(target_name))

    def cmd_warn(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, after = self._target(msg, rest)
        if not target_id:
            self._reply(msg, T.need_reply(), temp=True)
            return
        guard = self._guard_target(msg, target_id, is_admin)
        if guard:
            self._reply(msg, guard, temp=True)
            return
        member = self.state.member(chat_id, target_id, target_name)
        member["warns"] = int(member.get("warns") or 0) + 1
        member["notes"] = (after or "")[:200]
        count = member["warns"]
        self.state.log_action(chat_id, user_id, target_id, "warn")
        if count >= 3:
            try:
                self.api.restrict_member(chat_id, target_id,
                                         until_date=int(self.clock()) + 3600, can_send=False)
            except TgError:
                pass
            member["warns"] = 0
        self._reply(msg, T.warned(target_name, count, 3))

    def cmd_resetwarns(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, _ = self._target(msg, rest)
        if not target_id:
            self._reply(msg, T.need_reply(), temp=True)
            return
        member = self.state.member(chat_id, target_id, target_name)
        member["warns"] = 0
        self._reply(msg, "مسحت تحذيرات %s ✅" % T.esc(target_name))

    def cmd_muteall(self, msg, rest, settings, is_admin, name, user_id):
        self.api.call("setChatPermissions", {
            "chat_id": msg["chat"]["id"],
            "permissions": {"can_send_messages": False},
            "use_independent_chat_permissions": True})
        self.state.log_action(msg["chat"]["id"], user_id, 0, "muteall")
        self._reply(msg, "قفلت الكلام للكل 🔒 المشرفين بس اللي يقدروا يتكلموا.")

    def cmd_unmuteall(self, msg, rest, settings, is_admin, name, user_id):
        self.api.call("setChatPermissions", {
            "chat_id": msg["chat"]["id"],
            "permissions": {"can_send_messages": True, "can_send_audios": True,
                            "can_send_documents": True, "can_send_photos": True,
                            "can_send_videos": True, "can_send_video_notes": True,
                            "can_send_voice_notes": True, "can_send_polls": True,
                            "can_send_other_messages": True,
                            "can_add_web_page_previews": True},
            "use_independent_chat_permissions": True})
        self.state.log_action(msg["chat"]["id"], user_id, 0, "unmuteall")
        self._reply(msg, "فتحت الكلام للكل 🔓")

    # ---------------------------------------------------------------- أقفال
    def cmd_lock(self, msg, rest, settings, is_admin, name, user_id):
        self._set_lock(msg, rest, True)

    def cmd_unlock(self, msg, rest, settings, is_admin, name, user_id):
        self._set_lock(msg, rest, False)

    def _set_lock(self, msg, rest, on):
        chat_id = msg["chat"]["id"]
        key = _norm(rest).strip()
        if not key:
            self._reply(msg, "اكتب: <code>قفل الروابط</code> أو <code>قفل الصور</code> "
                             "أو <code>قفل السبام</code> 🙏", temp=True)
            return
        settings = self.state.settings(chat_id)
        word = "قفلت" if on else "فتحت"
        if key in ("الروابط", "روابط", "لينكات", "اللينكات", "لينك"):
            settings["antilink"]["on"] = on
            self._reply(msg, "%s الروابط %s" % (word, "🔒" if on else "🔓"))
            self.state.touch()
            return
        if key in ("السبام", "سبام", "التكرار", "تكرار"):
            settings["antispam"]["on"] = on
            self._reply(msg, "%s السبام والتكرار %s" % (word, "🔒" if on else "🔓"))
            self.state.touch()
            return
        if key in ("الفلود", "فلود", "الزحمة"):
            settings["antiflood"]["on"] = on
            self._reply(msg, "%s مانع الفلود %s" % (word, "🔒" if on else "🔓"))
            self.state.touch()
            return
        if key in ("الفوروارد", "فوروارد", "التحويل", "تحويل"):
            settings["antiforward"]["on"] = on
            settings["locks"]["forward"] = on
            self._reply(msg, "%s الفوروارد %s" % (word, "🔒" if on else "🔓"))
            self.state.touch()
            return
        lock = LOCK_NAMES.get(key) or LOCK_NAMES.get(key.replace("ال", "", 1))
        if not lock:
            self._reply(msg, "مش فاهمة تقفل إيه بالظبط 🤔 جرب: روابط، سبام، صور، فيديو، "
                             "ملصقات، متحركة، صوت، ميديا، يوزر", temp=True)
            return
        settings["locks"][lock] = on
        self.state.touch()
        self._reply(msg, "%s %s %s" % (word, LOCK_LABELS.get(lock, lock), "🔒" if on else "🔓"))

    # ---------------------------------------------------------------- ترحيب/تحقق
    def cmd_welcome(self, msg, rest, settings, is_admin, name, user_id):
        self.state.settings(msg["chat"]["id"])["welcome"]["on"] = True
        self.state.touch()
        self._reply(msg, "الترحيب شغال ✅ أي عضو جديد هيرحب بيه.")

    def cmd_welcome_off(self, msg, rest, settings, is_admin, name, user_id):
        self.state.settings(msg["chat"]["id"])["welcome"]["on"] = False
        self.state.touch()
        self._reply(msg, "قفلت الترحيب ❌")

    def cmd_setwelcome(self, msg, rest, settings, is_admin, name, user_id):
        if not (rest or "").strip():
            self._reply(msg, "اكتب: <code>رسالة الترحيب</code> وبعدها الكلام، "
                             "واستخدم {name} لاسم العضو و{group} لاسم الجروب.")
            return
        self.state.settings(msg["chat"]["id"])["welcome"]["text"] = rest.strip()[:600]
        self.state.touch()
        self._reply(msg, "ظبطت رسالة الترحيب ✅\nهتظهر كده:\n\n" + rest.strip()[:600])

    def cmd_captcha(self, msg, rest, settings, is_admin, name, user_id):
        if not self.bot_is_admin(msg["chat"]["id"]):
            self._reply(msg, T.bot_not_admin())
            return
        mode = "math" if _norm(rest) in ("مساله", "مسألة", "حساب", "math") else "button"
        settings["captcha"]["on"] = True
        settings["captcha"]["mode"] = mode
        self.state.touch()
        self._reply(msg, "التحقق شغال ✅ (%s) — أي عضو جديد هيتكتم لحد ما يحلّه."
                    % ("مسألة حساب" if mode == "math" else "زرار"))

    def cmd_captcha_off(self, msg, rest, settings, is_admin, name, user_id):
        settings["captcha"]["on"] = False
        self.state.touch()
        self._reply(msg, "قفلت التحقق ❌")

    # ---------------------------------------------------------------- تقارير
    def cmd_print(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, _ = self._target(msg, rest)
        if not target_id:
            self._reply(msg, T.need_reply(), temp=True)
            return
        member = self.state.get_member(chat_id, target_id) or {}
        chat = self.state.chat(chat_id)
        ban = (chat.get("bans") or {}).get(str(target_id))
        actions = [a for a in chat.get("actions", []) if int(a.get("target") or 0) == target_id]
        last_by = actions[-1]["by"] if actions else ""
        mute = "مكتوم" if (member.get("mute_until") or 0) > self.clock() else ""
        self._reply(msg, T.print_block(target_name, member.get("warns", 0), mute,
                                       "محظور" if ban else "",
                                       len(actions), last_by))

    def cmd_bans(self, msg, rest, settings, is_admin, name, user_id):
        chat = self.state.chat(msg["chat"]["id"])
        bans = chat.get("bans") or {}
        if not bans:
            self._reply(msg, "مفيش حد محظور هنا ✅")
            return
        lines = ["<b>المحظورين (%d)</b> 🚫" % len(bans)]
        for uid, info in list(bans.items())[:30]:
            reason = (" — " + T.esc(info.get("reason"))) if info.get("reason") else ""
            lines.append("• <code>%s</code>%s" % (uid, reason))
        self._reply(msg, "\n".join(lines))

    # ================================================================ الاقتصاد
    def _apply_interest(self, member):
        now = int(self.clock())
        bank = int(member.get("bank") or 0)
        ts = int(member.get("bank_ts") or 0)
        if bank <= 0 or ts <= 0:
            member["bank_ts"] = now
            return member
        days = (now - ts) / 86400.0
        if days >= 0.25:
            gain = int(bank * 0.02 * days)
            if gain > 0:
                member["bank"] = bank + gain
            member["bank_ts"] = now
            self.state.touch()
        return member

    def cmd_wallet(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, _ = self._target(msg, rest)
        if target_id:
            member = self.state.get_member(chat_id, target_id) or {}
            self._reply(msg, T.wallet_line(target_name, int(member.get("wallet") or 0),
                                           int(member.get("bank") or 0)))
            return
        member = self.state.member(chat_id, user_id, name)
        self._apply_interest(member)
        self._reply(msg, T.wallet_line(name, int(member.get("wallet") or 0),
                                       int(member.get("bank") or 0)))

    def cmd_salary(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        member = self.state.member(chat_id, user_id, name)
        now = int(self.clock())
        last = int(member.get("last_salary") or 0)
        if last and now - last < 86400:
            self._reply(msg, T.salary_wait(T.fmt_remaining(86400 - (now - last))))
            return
        streak = 1
        if last and now - last < 172800:
            streak = int(member.get("salary_streak") or 1) + 1
        member["salary_streak"] = streak
        base = int(settings.get("economy", {}).get("salary") or 200)
        amount = base + 20 * min(streak - 1, 10)
        member["wallet"] = int(member.get("wallet") or 0) + amount
        member["last_salary"] = now
        self.state.touch()
        self._reply(msg, T.salary_ok(amount, streak))

    def cmd_deposit(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        member = self.state.member(chat_id, user_id, name)
        amount = U.to_int(rest, 0)
        if amount <= 0:
            self._reply(msg, "اكتب المبلغ: <code>ايداع 100</code>", temp=True)
            return
        if int(member.get("wallet") or 0) < amount:
            self._reply(msg, T.no_money())
            return
        member["wallet"] = int(member.get("wallet") or 0) - amount
        self._apply_interest(member)
        member["bank"] = int(member.get("bank") or 0) + amount
        member["bank_ts"] = int(self.clock())
        self.state.touch()
        self._reply(msg, T.deposit_ok(amount, member["bank"]))

    def cmd_withdraw(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        member = self.state.member(chat_id, user_id, name)
        amount = U.to_int(rest, 0)
        if amount <= 0:
            self._reply(msg, "اكتب المبلغ: <code>سحب 100</code>", temp=True)
            return
        self._apply_interest(member)
        if int(member.get("bank") or 0) < amount:
            self._reply(msg, "البنك مفيهوش المبلغ ده 😅")
            return
        member["bank"] = int(member.get("bank") or 0) - amount
        member["wallet"] = int(member.get("wallet") or 0) + amount
        self.state.touch()
        self._reply(msg, T.withdraw_ok(amount, member["bank"]))

    def cmd_transfer(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, after = self._target(msg, rest)
        amount = U.to_int(after or rest, 0)
        if not target_id:
            self._reply(msg, "رد على رسالة العضو واكتب: <code>تحويل 100</code>", temp=True)
            return
        if target_id == user_id:
            self._reply(msg, T.transfer_bad())
            return
        if amount <= 0:
            self._reply(msg, "اكتب المبلغ: <code>تحويل 100</code>", temp=True)
            return
        sender = self.state.member(chat_id, user_id, name)
        if int(sender.get("wallet") or 0) < amount:
            self._reply(msg, T.no_money())
            return
        sender["wallet"] = int(sender.get("wallet") or 0) - amount
        receiver = self.state.member(chat_id, target_id, target_name)
        receiver["wallet"] = int(receiver.get("wallet") or 0) + amount
        self.state.touch()
        self._reply(msg, T.transfer_ok(amount, target_name))

    def cmd_rob(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        target_id, target_name, _ = self._target(msg, rest)
        if not target_id:
            self._reply(msg, "رد على رسالة العضو واكتب: <code>سرقة</code>", temp=True)
            return
        if target_id == user_id:
            self._reply(msg, "بتسرق نفسك؟ 😅")
            return
        thief = self.state.member(chat_id, user_id, name)
        now = int(self.clock())
        since = now - int(thief.get("last_rob") or 0)
        if since < 3600:
            self._reply(msg, T.rob_cooldown(T.fmt_remaining(3600 - since)))
            return
        thief["last_rob"] = now
        victim = self.state.member(chat_id, target_id, target_name)
        loot = int(victim.get("wallet") or 0)
        if loot < 10:
            self._reply(msg, T.rob_nothing(target_name))
            return
        amount = max(10, min(int(loot * 0.25), 500))
        if self.rng.random() < 0.45:
            victim["wallet"] = loot - amount
            thief["wallet"] = int(thief.get("wallet") or 0) + amount
            self.state.touch()
            self._reply(msg, T.rob_win(amount, target_name))
        else:
            penalty = min(int(thief.get("wallet") or 0), amount)
            thief["wallet"] = int(thief.get("wallet") or 0) - penalty
            victim["wallet"] = loot + penalty
            self.state.touch()
            self._reply(msg, T.rob_lose(penalty, target_name))

    def cmd_top(self, msg, rest, settings, is_admin, name, user_id):
        chat = self.state.chat(msg["chat"]["id"])
        rows = []
        for uid, m in (chat.get("members") or {}).items():
            total = int(m.get("wallet") or 0) + int(m.get("bank") or 0)
            if total > 0:
                rows.append((m.get("name") or uid, total))
        rows.sort(key=lambda x: -x[1])
        self._reply(msg, T.top_list("أغنى ١٠ في الجروب", rows[:10]))

    def cmd_top_active(self, msg, rest, settings, is_admin, name, user_id):
        chat = self.state.chat(msg["chat"]["id"])
        by_user = (chat.get("stats") or {}).get("by_user") or {}
        rows = []
        for uid, count in by_user.items():
            member = (chat.get("members") or {}).get(str(uid)) or {}
            rows.append((member.get("name") or uid, int(count)))
        rows.sort(key=lambda x: -x[1])
        self._reply(msg, T.top_list("أكثر ١٠ تفاعلًا النهاردة", rows[:10]))

    # ================================================================ همسة
    def cmd_whisper(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        if not settings.get("whisper", {}).get("on", True):
            return
        target_id, target_name, after = self._target(msg, rest)
        if not target_id:
            self._reply(msg, T.WHISPER_HELP, temp=True)
            return
        if target_id == user_id:
            self._reply(msg, T.whisper_self(), temp=True)
            return
        body = (rest or "").strip()
        for token in (target_name, "@" + (target_name or "")):
            if token and body.startswith(token):
                body = body[len(token):].strip()
        if not body:
            self._reply(msg, "اكتب كلام الهمسة بعد الأمر: <code>همسة كلامك</code>", temp=True)
            return
        try:
            self.api.send_message(target_id, "🤫 <b>همسة من %s</b>\n%s"
                                  % (T.esc(name), T.esc(body)))
        except TgError:
            self._reply(msg, T.whisper_failed(), temp=True)
            return
        self._reply(msg, T.whisper_sent(target_name), temp=True)
        self._delete(chat_id, msg.get("message_id"))

    # ================================================================ الألعاب
    def _game_close(self, chat_id):
        self.games.pop(chat_id, None)

    def _game_reward(self, chat_id, user_id, name, coins, points=1):
        member = self.state.member(chat_id, user_id, name)
        member["wallet"] = int(member.get("wallet") or 0) + coins
        member["points"] = int(member.get("points") or 0) + points
        member["wins"] = int(member.get("wins") or 0) + 1
        chat = self.state.chat(chat_id)
        chat["stats"]["games"] = int(chat["stats"].get("games") or 0) + 1
        self.state.touch()

    def cmd_rps(self, msg, rest, settings, is_admin, name, user_id):
        buttons = [[{"text": "✊ حجر", "callback_data": "rps:rock"},
                    {"text": "✋ ورقة", "callback_data": "rps:paper"},
                    {"text": "✌️ مقص", "callback_data": "rps:scissors"}]]
        self._reply(msg, "يلا نلعب 🌸 اختار إيدك:", buttons=buttons)

    def cmd_quiz(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        question, options, answer = self.rng.choice(gmod.QUIZZES)
        buttons = [[{"text": opt, "callback_data": "quiz:%d" % i}]
                   for i, opt in enumerate(options)]
        sent = self._reply(msg, "❓ <b>%s</b>\nعندك ٢٥ ثانية." % T.esc(question),
                           buttons=buttons)
        if not sent:
            return
        self.games[chat_id] = {"kind": "quiz", "answer": answer, "options": options,
                               "msg": sent.get("message_id"), "by": user_id,
                               "deadline": self.clock() + 25}
        if self.sched:
            self.sched.call_later(25, self._game_timeout, chat_id, sent.get("message_id"))

    def cmd_riddle(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        question, answer, accept = self.rng.choice(gmod.RIDDLES)
        sent = self._reply(msg, "🧩 <b>فزورة</b>\n%s\n\nاكتبوا الإجابة هنا 👇" % T.esc(question))
        if not sent:
            return
        self.games[chat_id] = {"kind": "riddle", "answer": answer, "accept": accept,
                               "msg": sent.get("message_id"), "by": user_id,
                               "deadline": self.clock() + 90}
        if self.sched:
            self.sched.call_later(90, self._game_timeout, chat_id, sent.get("message_id"))

    def cmd_emoji(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        emojis, answer, accept, hint = self.rng.choice(gmod.EMOJI_PUZZLES)
        sent = self._reply(msg, "🎨 <b>خمّن من الإيموجي</b>\n%s\nتلميح: %s"
                           % (emojis, T.esc(hint)))
        if not sent:
            return
        self.games[chat_id] = {"kind": "emoji", "answer": answer, "accept": accept,
                               "msg": sent.get("message_id"), "by": user_id,
                               "deadline": self.clock() + 90}
        if self.sched:
            self.sched.call_later(90, self._game_timeout, chat_id, sent.get("message_id"))

    def cmd_guess(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        number = self.rng.randint(1, 50)
        sent = self._reply(msg, "🔢 <b>خمّن الرقم</b>\nاخترت رقم من ١ لـ ٥٠ — اكتبوا تخميناتكم 👇")
        if not sent:
            return
        self.games[chat_id] = {"kind": "guess", "answer": number,
                               "msg": sent.get("message_id"), "by": user_id,
                               "deadline": self.clock() + 120, "tries": 0}
        if self.sched:
            self.sched.call_later(120, self._game_timeout, chat_id, sent.get("message_id"))

    def cmd_xo(self, msg, rest, settings, is_admin, name, user_id):
        chat_id = msg["chat"]["id"]
        self.games[chat_id] = {"kind": "xo", "board": gmod.xo_new(), "players": [user_id],
                               "names": {user_id: name}, "turn": 0, "marks": {},
                               "msg": None, "deadline": self.clock() + 180}
        sent = self._reply(msg, "⭕ <b>إكس أو</b>\n%s يلعب X — محتاجين لاعب تاني، "
                                "اضغط «انضم» 👇" % T.esc(name),
                           buttons=[[{"text": "انضم 🙋", "callback_data": "xo:join"}]])
        if sent:
            self.games[chat_id]["msg"] = sent.get("message_id")
        if self.sched:
            self.sched.call_later(180, self._xo_timeout, chat_id)

    def _xo_timeout(self, chat_id):
        game = self.games.get(chat_id)
        if not game or game.get("kind") != "xo":
            return
        if self.clock() < game.get("deadline", 0) - 2:
            return
        self._game_close(chat_id)
        if game.get("msg"):
            self.api.edit_message(chat_id, game["msg"], "⭕ قفلت لعبة إكس أو، الوقت خلص.")

    def _game_timeout(self, chat_id, message_id):
        game = self.games.get(chat_id)
        if not game or game.get("msg") != message_id:
            return
        if self.clock() < game.get("deadline", 0) - 2:
            return
        kind = game.get("kind")
        answer = game.get("answer")
        self._game_close(chat_id)
        if kind == "quiz":
            self.api.edit_message(chat_id, message_id,
                                  T.QUIZ_TIMEOUT.format(answer=T.esc(str(answer))))
        elif kind in ("riddle", "emoji"):
            self.api.edit_message(chat_id, message_id,
                                  T.RIDDLE_TIMEOUT.format(answer=T.esc(str(answer))))
        elif kind == "guess":
            self.api.edit_message(chat_id, message_id,
                                  "🔢 محدش عرف الرقم — كان <b>%s</b>" % T.esc(str(answer)))

    def _answer_active_game(self, msg, norm):
        chat_id = msg["chat"]["id"]
        game = self.games.get(chat_id)
        if not game or game.get("kind") not in ("riddle", "emoji", "guess"):
            return False
        sender = msg.get("from") or {}
        uid = int(sender["id"])
        name = self._member_name(sender)
        if game["kind"] == "guess":
            number = U.to_int(norm, -1)
            if number < 0:
                return False
            game["tries"] = int(game.get("tries") or 0) + 1
            if number == game["answer"]:
                self._game_close(chat_id)
                self._game_reward(chat_id, uid, name, 15)
                self._reply(msg, "صح يا %s! الرقم كان <b>%d</b> 🎉 +15"
                            % (T.esc(name), number))
                return True
            if game["tries"] % 3 == 0:
                hint = "أكبر" if number < game["answer"] else "أصغر"
                self._reply(msg, "لأ، الرقم اللي في دماغي %s من كده 👀" % hint, temp=True)
            return True
        accept = [U.normalize_ar(a) for a in (game.get("accept") or [game.get("answer")])]
        if norm in accept or norm == U.normalize_ar(str(game.get("answer"))):
            self._game_close(chat_id)
            self._game_reward(chat_id, uid, name, 20)
            self._reply(msg, "برافو يا %s! الإجابة <b>%s</b> 🎉 +20"
                        % (T.esc(name), T.esc(str(game.get("answer")))))
            return True
        return False

    # ================================================================ أزرار
    def on_callback(self, cq):
        data = cq.get("data") or ""
        sender = cq.get("from") or {}
        msg = cq.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        uid = int(sender.get("id") or 0)
        name = self._member_name(sender)
        if not chat_id or not data:
            return
        if data.startswith("cap:"):
            self._cb_captcha(cq, data, chat_id, uid, name)
        elif data.startswith("rps:"):
            self._cb_rps(cq, data, chat_id, uid, name)
        elif data.startswith("quiz:"):
            self._cb_quiz(cq, data, chat_id, uid, name)
        elif data.startswith("xo:"):
            self._cb_xo(cq, data, chat_id, uid, name)

    def _cb_captcha(self, cq, data, chat_id, uid, name):
        parts = data.split(":")
        target = U.to_int(parts[1], 0) if len(parts) > 1 else 0
        item = self.captcha.get(chat_id, {}).get(str(target))
        if uid != target:
            self.api.answer_callback(cq["id"], "الزرار ده مش ليك 🙂", alert=True)
            return
        if not item:
            self.api.answer_callback(cq["id"], "خلصت التحقق خلاص ✅")
            return
        self.api.answer_callback(cq["id"], "تمام ✅")
        self._captcha_pass(chat_id, uid, name, item)

    def _cb_rps(self, cq, data, chat_id, uid, name):
        move = data.split(":", 1)[1]
        if move not in gmod.RPS_AR:
            self.api.answer_callback(cq["id"])
            return
        bot_move = self.rng.choice(list(gmod.RPS_AR))
        result = gmod.rps_result(move, bot_move)
        if result == "win":
            self._game_reward(chat_id, uid, name, 15)
            text = self.rng.choice(T.RPS_WIN).format(move=gmod.RPS_AR[move],
                                                     mine=gmod.RPS_AR[bot_move], coins=15)
        elif result == "lose":
            text = self.rng.choice(T.RPS_LOSE).format(move=gmod.RPS_AR[move],
                                                      mine=gmod.RPS_AR[bot_move])
        else:
            text = self.rng.choice(T.RPS_DRAW).format(mine=gmod.RPS_AR[bot_move])
        self.api.answer_callback(cq["id"], "%s ضد %s" % (gmod.RPS_AR[move],
                                                         gmod.RPS_AR[bot_move]))
        self._send(chat_id, "%s\n%s" % (T.user_link(uid, name), text))

    def _cb_quiz(self, cq, data, chat_id, uid, name):
        game = self.games.get(chat_id)
        if not game or game.get("kind") != "quiz":
            self.api.answer_callback(cq["id"], "السؤال ده خلص 🙂")
            return
        idx = U.to_int(data.split(":", 1)[1], -1)
        options = game.get("options") or []
        if not (0 <= idx < len(options)):
            self.api.answer_callback(cq["id"])
            return
        picked = options[idx]
        answer = str(game.get("answer"))
        if U.normalize_ar(picked) == U.normalize_ar(answer):
            self._game_close(chat_id)
            self._game_reward(chat_id, uid, name, 20)
            self.api.answer_callback(cq["id"], "صح ✅")
            self.api.edit_message(chat_id, game.get("msg"),
                                  "✅ <b>%s</b>\n%s جاوب صح: <b>%s</b> — +20"
                                  % (T.esc(answer), T.user_link(uid, name), T.esc(picked)))
        else:
            self.api.answer_callback(cq["id"], "غلط ❌ جرب تاني", alert=False)

    def _cb_xo(self, cq, data, chat_id, uid, name):
        game = self.games.get(chat_id)
        if not game or game.get("kind") != "xo":
            self.api.answer_callback(cq["id"], "مفيش لعبة شغالة، اكتب «اكس او» 🙂")
            return
        payload = data.split(":", 1)[1]
        if payload == "join":
            if uid in game["players"]:
                self.api.answer_callback(cq["id"], "انت معانا خلاص 😄")
                return
            if len(game["players"]) >= 2:
                self.api.answer_callback(cq["id"], "اللعبة كاملة، استنى الدور الجاي")
                return
            game["players"].append(uid)
            game["names"][uid] = name
            game["marks"] = {game["players"][0]: "X", uid: "O"}
            game["turn"] = 0
            game["deadline"] = self.clock() + 180
            self.api.answer_callback(cq["id"], "دخلت اللعبة ✌️")
            first = game["names"][game["players"][0]]
            self.api.edit_message(chat_id, game["msg"],
                                  "⭕ <b>إكس أو</b>\n%s (X) ضد %s (O)\nدور %s"
                                  % (T.esc(first), T.esc(name), T.esc(first)),
                                  buttons=gmod.xo_board_buttons(game["board"]))
            return
        idx = U.to_int(payload, -1)
        if len(game["players"]) < 2:
            self.api.answer_callback(cq["id"], "مستنيين لاعب تاني ينضم 🙋")
            return
        current = game["players"][game["turn"] % 2]
        if uid != current:
            self.api.answer_callback(cq["id"], "الدور مش دورك 🙂", alert=False)
            return
        if not (0 <= idx <= 8) or game["board"][idx] != " ":
            self.api.answer_callback(cq["id"], "المربع ده مش فاضي")
            return
        mark = game["marks"].get(uid, "X")
        game["board"][idx] = mark
        winner = gmod.xo_winner(game["board"])
        if winner == "draw":
            self._game_close(chat_id)
            self.api.answer_callback(cq["id"], "تعادل 🤝")
            self.api.edit_message(chat_id, game["msg"], T.XO_DRAW,
                                  buttons=gmod.xo_board_buttons(game["board"]))
            return
        if winner:
            self._game_close(chat_id)
            self._game_reward(chat_id, uid, name, 30)
            self.api.answer_callback(cq["id"], "كسبت 🎉")
            self.api.edit_message(chat_id, game["msg"],
                                  T.XO_WIN.format(name=T.user_link(uid, name), coins=30),
                                  buttons=gmod.xo_board_buttons(game["board"]))
            return
        game["turn"] += 1
        game["deadline"] = self.clock() + 180
        nxt = game["players"][game["turn"] % 2]
        self.api.answer_callback(cq["id"])
        self.api.edit_message(chat_id, game["msg"],
                              "⭕ <b>إكس أو</b>\nدور %s — %s"
                              % (T.user_link(nxt, game["names"].get(nxt, "عضو")),
                                 game["marks"].get(nxt, "X")),
                              buttons=gmod.xo_board_buttons(game["board"]))
