# -*- coding: utf-8 -*-
"""تجميع جومانا: بتبني العميل والحالة والموجّه، وبتستقبل تحديثات الويبهوك."""
import logging
import os
import threading
import time

from . import ai as aibrain
from . import texts as T
from .api import Telegram, TgError
from .router import Router
from .sched import Scheduler
from .state import State

log = logging.getLogger("tg.service")

COMMANDS = [
    {"command": "start", "description": "ابدأ من هنا"},
    {"command": "help", "description": "كل أوامر جومانا"},
    {"command": "wallet", "description": "رصيدي في الاقتصاد"},
    {"command": "salary", "description": "استلم راتبك اليومي"},
    {"command": "top", "description": "أغنى الأعضاء"},
    {"command": "stats", "description": "إحصائيات الجروب"},
    {"command": "id", "description": "رقمك ورقم الجروب"},
]

DESCRIPTION = T.PROFILE_DESCRIPTION


class TgService:
    """واجهة واحدة للخدمة: handle_update + health + start."""

    def __init__(self, token, store=None, webhook_secret="", webhook_url="",
                 api=None, clock=time.time, rng=None, autostart=True,
                 profile=True, state=None, sched=None, flush_interval=1800,
                 owner_id=0, owner_name="", groq_key="", openrouter_key=""):
        self.token = (token or "").strip()
        self.store = store
        self.webhook_secret = webhook_secret or ""
        self.webhook_url = webhook_url or ""
        self.clock = clock
        self.api = api or Telegram(self.token)
        self.state = state or State(store=store, clock=clock,
                                    flush_interval=flush_interval)
        self.sched = sched or Scheduler(clock=clock)
        self.ai = aibrain.AiBrain(
            state=self.state,
            clock=clock,
            groq_key=groq_key or os.environ.get("GROQ_API_KEY") or "",
            groq_model=os.environ.get("TG_AI_MODEL") or "openai/gpt-oss-120b",
            openrouter_key=openrouter_key or os.environ.get("OPENROUTER_API_KEY") or "",
            openrouter_models=(os.environ.get("TG_AI_FALLBACK_MODELS")
                               or "meta/muse-ember-1.1:free,recursive/flint-v1.1:free").split(","),
            daily_cap=int(os.environ.get("TG_AI_DAILY_CAP") or 200))
        self.router = Router(self.api, self.state, self.sched, clock=clock, rng=rng,
                             owner_id=owner_id, owner_name=owner_name or "أحمد",
                             ai=self.ai)
        self.profile = profile
        self.owner_name = owner_name or "أحمد"
        self.owner_id = int(owner_id or 0)
        self.owner_handle = (os.environ.get("TG_OWNER_HANDLE") or "").strip().lstrip("@")
        self.profile_error = ""
        self.ready = False
        self.error = ""
        self.me = {}
        self.started_at = 0

    # ------------------------------------------------------------ تشغيل
    def start(self, async_profile=True):
        self.started_at = int(self.clock())
        try:
            self.state.load()
        except Exception as exc:  # noqa: BLE001
            log.exception("تحميل الحالة فشل")
            self.error = "state: %s" % exc
        self.sched.start()
        try:
            me = self.api.get_me() or {}
            self.me = me
            self.router.bot_id = int(me.get("id") or 0)
            self.router.bot_username = (me.get("username") or "").lower()
            self.ready = bool(me.get("id"))
        except TgError as exc:
            log.error("getMe فشل: %s", exc)
            self.error = "getMe: %s" % exc
            return False

        self._resolve_owner_handle()
        self.sched.call_later(120, self._flush_loop)
        if self.webhook_url:
            self.set_webhook()
        if self.profile:
            if async_profile:
                threading.Thread(target=self._setup_profile, name="tg-profile",
                                 daemon=True).start()
            else:
                self._setup_profile()
        return True

    def stop(self):
        try:
            self.sched.stop()
        except Exception:  # noqa: BLE001
            pass

    def _resolve_owner_handle(self):
        """يوزرنيم أحمد: من الحالة (اتسجل من تحديثاته) أو من تيليجرام نفسه."""
        if not self.owner_handle:
            cached = (self.state.data.get("owner_handle") or "").strip().lstrip("@")
            if cached:
                self.owner_handle = cached
        if not self.owner_handle and self.owner_id:
            for chat in self.state.chats():
                try:
                    member = (self.api.get_chat_member(chat.get("id"), self.owner_id)
                              or {}).get("user") or {}
                except TgError as exc:
                    log.warning("جلب يوزرنيم المالك فشل: %s", str(exc)[:120])
                    continue
                handle = (member.get("username") or "").strip().lstrip("@")
                if handle:
                    self.owner_handle = handle
                    self.state.data["owner_handle"] = handle
                    self.state.touch()
                    break
        if self.owner_handle:
            self.router.owner_label = "%s @%s" % (self.owner_name, self.owner_handle)
        else:
            self.router.owner_label = self.owner_name
        label = self.router.owner_label
        self.router.persona.owner_credit = label
        self.router.talk.owner_credit = label
        self.router.talk.persona.owner_credit = label
        return label

    def _setup_profile(self):
        """تيليجرام بيحدد تغيير الاسم (تقريبًا مرة في اليوم)، فبنغيّره بس لو مختلف."""
        current = (self.me or {}).get("first_name") or ""
        if current != T.BOT_NAME:
            try:
                self.api.set_my_name(T.BOT_NAME)
            except TgError as exc:
                self.profile_error = "name: %s" % str(exc)[:120]
                log.warning("تغيير الاسم مؤجل (تيليجرام ليميت): %s", str(exc)[:120])
        for fn, arg in ((self.api.set_my_description,
                         DESCRIPTION.format(owner=self.router.owner_label)),
                        (self.api.set_my_short_description,
                         T.PROFILE_SHORT),
                        (self.api.set_my_commands, COMMANDS)):
            try:
                fn(arg)
            except TgError as exc:
                self.profile_error = "profile: %s" % str(exc)[:120]
                log.warning("إعداد بروفايل اتأجل: %s", str(exc)[:120])

    def _flush_loop(self):
        try:
            if self.state.dirty:
                self.state.save()
        except Exception:  # noqa: BLE001
            log.exception("حفظ دوري فشل")
        self._resolve_owner_handle()
        self.sched.call_later(120, self._flush_loop)
        if self.webhook_url:
            self.set_webhook()

    def set_webhook(self, url=None):
        url = url or self.webhook_url
        if not url:
            return None
        try:
            return self.api.set_webhook(url, secret_token=self.webhook_secret or None,
                                        drop_pending=False)
        except TgError as exc:
            log.error("setWebhook فشل: %s", exc)
            return None

    # ------------------------------------------------------------ استقبال
    def check_secret(self, header_value):
        if not self.webhook_secret:
            return True
        return header_value == self.webhook_secret

    def handle_update(self, payload):
        if not isinstance(payload, dict):
            return
        self.router.handle_update(payload)
        if self.state.dirty and (self.clock() - self.state._last_flush) > 20:
            self.state.save()

    # ------------------------------------------------------------ صحة
    def health(self):
        info = {}
        try:
            info = self.api.get_webhook_info() or {}
        except TgError:
            info = {}
        return {
            "ready": self.ready,
            "username": self.me.get("username"),
            "bot_id": self.me.get("id"),
            "name": self.me.get("first_name"),
            "chats": len(self.state.chats()),
            "webhook_url": info.get("url") or "",
            "pending_updates": info.get("pending_update_count"),
            "last_error": info.get("last_error_message") or self.error or "",
            "owner_handle": self.owner_handle,
            "ai": self.ai.health(),
            "profile_error": self.profile_error,
            "timers": self.sched.pending(),
            "uptime": int(self.clock() - self.started_at) if self.started_at else 0,
        }


def build_service(env_store=None, root=None):
    """من متغيرات البيئة: TG_BOT_TOKEN, TG_WEBHOOK_SECRET, TG_PUBLIC_URL."""
    token = (os.environ.get("TG_BOT_TOKEN") or "").strip()
    if not token:
        return None
    return TgService(
        token=token,
        store=env_store,
        webhook_secret=(os.environ.get("TG_WEBHOOK_SECRET") or "").strip(),
        webhook_url=(os.environ.get("TG_PUBLIC_URL") or "").strip(),
    )
