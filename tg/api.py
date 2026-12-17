# -*- coding: utf-8 -*-
"""عميل Telegram Bot API على stdlib بس — مفيش مكتبات زيادة على السيرفر."""
import collections
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("tg.api")


class TgError(Exception):
    def __init__(self, method, status, description, retry_after=None):
        self.method = method
        self.status = status
        self.description = description
        self.retry_after = retry_after
        super().__init__("%s: %s %s" % (method, status, description))


def _transport(method, url, headers, body, timeout=20):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except urllib.error.URLError as e:
        return 0, json.dumps({"ok": False, "description": "network: %s" % e.reason}).encode()


class Telegram:
    """غلاف رقيق: كل ميثود بترجع result أو بترمي TgError."""

    def __init__(self, token, api_base="https://api.telegram.org", transport=None,
                 timeout=20, sleep=time.sleep):
        self.token = (token or "").strip()
        self.api_base = (api_base or "https://api.telegram.org").rstrip("/")
        self.transport = transport or _transport
        self.timeout = timeout
        self.sleep = sleep
        self.calls = 0
        self.sent = collections.deque(maxlen=80)

    # ------------------------------------------------------------ core
    def call(self, method, params=None, retries=1):
        if not self.token:
            raise TgError(method, 0, "no token")
        url = "%s/bot%s/%s" % (self.api_base, self.token, method)
        body = json.dumps(params or {}, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        attempt = 0
        while True:
            self.calls += 1
            status, raw = self.transport("POST", url, headers, body, self.timeout)
            try:
                data = json.loads(raw.decode("utf-8") or "{}")
            except ValueError:
                data = {"ok": False, "description": "bad json from telegram"}
            if data.get("ok"):
                return data.get("result")
            desc = str(data.get("description") or "error")
            retry_after = (data.get("parameters") or {}).get("retry_after")
            if status == 429 and attempt < retries:
                wait = min(int(retry_after or 2), 5)
                log.warning("تيليجرام ريت-ليمت على %s، هستنى %ss", method, wait)
                self.sleep(wait)
                attempt += 1
                continue
            if status in (0, 500, 502, 503, 504) and attempt < retries:
                self.sleep(1)
                attempt += 1
                continue
            raise TgError(method, status, desc, retry_after)

    def safe(self, method, params=None, retries=1):
        """زي call بس بترجع None بدل ما ترمي — للردود اللي مش حرجة."""
        try:
            return self.call(method, params, retries=retries)
        except TgError as exc:
            log.warning("فشل %s: %s", method, exc)
            return None

    # ------------------------------------------------------------ معلومات
    def get_me(self):
        return self.call("getMe")

    def set_webhook(self, url, secret_token=None, drop_pending=False):
        params = {"url": url, "max_connections": 40,
                  "allowed_updates": ["message", "edited_message", "callback_query",
                                      "chat_member", "my_chat_member", "chat_join_request",
                                      "inline_query"]}
        if secret_token:
            params["secret_token"] = secret_token
        if drop_pending:
            params["drop_pending_updates"] = True
        return self.call("setWebhook", params)

    def get_webhook_info(self):
        return self.call("getWebhookInfo")

    def delete_webhook(self, drop_pending=True):
        return self.call("deleteWebhook", {"drop_pending_updates": drop_pending})

    def set_my_name(self, name):
        return self.safe("setMyName", {"name": name})

    def set_my_description(self, text):
        return self.safe("setMyDescription", {"description": text})

    def set_my_short_description(self, text):
        return self.safe("setMyShortDescription", {"short_description": text})

    def set_my_commands(self, commands):
        return self.safe("setMyCommands", {"commands": commands})

    # ------------------------------------------------------------ رسايل
    def send_message(self, chat_id, text, reply_to=None, buttons=None,
                     disable_preview=True, parse_mode="HTML", thread_id=None):
        params = {"chat_id": chat_id, "text": text, "parse_mode": parse_mode,
                  "link_preview_options": {"is_disabled": bool(disable_preview)}}
        if reply_to:
            params["reply_parameters"] = {"message_id": int(reply_to),
                                          "allow_sending_without_reply": True}
        if buttons:
            params["reply_markup"] = {"inline_keyboard": buttons}
        if thread_id:
            params["message_thread_id"] = int(thread_id)
        res = self.call("sendMessage", params)
        try:
            self.sent.append({"chat": chat_id, "text": text, "ts": int(time.time())})
        except Exception:  # noqa: BLE001
            pass
        return res

    def edit_message(self, chat_id, message_id, text, buttons=None):
        params = {"chat_id": chat_id, "message_id": int(message_id), "text": text,
                  "parse_mode": "HTML",
                  "link_preview_options": {"is_disabled": True}}
        if buttons is not None:
            params["reply_markup"] = {"inline_keyboard": buttons} if buttons else {"inline_keyboard": []}
        return self.safe("editMessageText", params)

    def delete_message(self, chat_id, message_id):
        return self.safe("deleteMessage", {"chat_id": chat_id, "message_id": int(message_id)})

    def answer_callback(self, callback_id, text=None, alert=False):
        params = {"callback_query_id": callback_id}
        if text:
            params["text"] = text[:190]
            params["show_alert"] = bool(alert)
        return self.safe("answerCallbackQuery", params)

    # ------------------------------------------------------------ إدارة
    def restrict_member(self, chat_id, user_id, until_date=None, can_send=True):
        perms = {"can_send_messages": bool(can_send)}
        if can_send:
            perms.update({"can_send_audios": True, "can_send_documents": True,
                          "can_send_photos": True, "can_send_videos": True,
                          "can_send_video_notes": True, "can_send_voice_notes": True,
                          "can_send_polls": True, "can_send_other_messages": True,
                          "can_add_web_page_previews": True,
                          "can_change_info": False, "can_invite_users": True,
                          "can_pin_messages": False})
        params = {"chat_id": chat_id, "user_id": int(user_id),
                  "permissions": perms, "use_independent_chat_permissions": True}
        if until_date:
            params["until_date"] = int(until_date)
        return self.call("restrictChatMember", params)

    def ban_member(self, chat_id, user_id, until_date=None):
        params = {"chat_id": chat_id, "user_id": int(user_id)}
        if until_date:
            params["until_date"] = int(until_date)
        return self.call("banChatMember", params)

    def unban_member(self, chat_id, user_id):
        return self.call("unbanChatMember", {"chat_id": chat_id, "user_id": int(user_id),
                                             "only_if_banned": True})

    def get_chat_member(self, chat_id, user_id):
        return self.call("getChatMember", {"chat_id": chat_id, "user_id": int(user_id)})

    def get_chat_administrators(self, chat_id):
        return self.call("getChatAdministrators", {"chat_id": chat_id})

    def get_chat(self, chat_id):
        return self.call("getChat", {"chat_id": chat_id})

    def get_chat_member_count(self, chat_id):
        return self.call("getChatMemberCount", {"chat_id": chat_id})

    def export_invite_link(self, chat_id):
        return self.call("exportChatInviteLink", {"chat_id": chat_id})

    def pin_message(self, chat_id, message_id):
        return self.safe("pinChatMessage", {"chat_id": chat_id, "message_id": int(message_id),
                                            "disable_notification": True})

    def send_chat_action(self, chat_id, action="typing"):
        return self.safe("sendChatAction", {"chat_id": chat_id, "action": action})
