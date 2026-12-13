#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Отправка сообщения «Люблю тебя» в новой вариации.

Использование:
    python send_love.py                # отправить (с защитой от дублей)
    python send_love.py --dry-run      # показать текст, ничего не отправлять
    python send_love.py --check        # проверить права токена
    python send_love.py --force        # отправить даже если вариация уже уходила
    python send_love.py --index 5      # выбрать вариацию №5
"""

import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from variations import VARIATIONS  # noqa: E402

API_BASE = "https://api.vk.com/method/"
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
DEDUP_WINDOW = 3000  # не повторять, если вариация уже уходила меньше чем 50 минут назад


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def get_token():
    token = os.environ.get("VK_TOKEN", "").strip()
    if not token:
        print("ОШИБКА: не задан токен VK_TOKEN (Settings -> Secrets and variables -> Actions -> VK_TOKEN).")
        sys.exit(1)
    return token


def api_call(method, params, token=None, retries=3):
    """Вызов метода VK API. При фатальной ошибке — выход с кодом 1."""
    data = dict(params)
    data["v"] = "5.199"
    if token:
        data["access_token"] = token
    body = urllib.parse.urlencode(data).encode("utf-8")
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                API_BASE + method,
                data=body,
                headers={"User-Agent": "vk-love-bot/1.0"},
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last_err = f"сетевая ошибка: {e}"
            time.sleep(3 * (attempt + 1))
            continue

        if "error" in payload:
            err = payload["error"]
            code = err.get("error_code")
            msg = err.get("error_msg", "")
            if code in (6, 9, 10):  # флуд-контроль / слишком часто — повторяем
                last_err = f"VK error {code}: {msg} (повтор {attempt + 1})"
                time.sleep(10 * (attempt + 1))
                continue
            print(f"ОШИБКА VK {code}: {msg}")
            if code == 5:
                print("-> Токен недействителен. Получите новый по инструкции в README.md")
            elif code == 7:
                print("-> У токена нет прав messages.")
            elif code in (901, 902):
                print("-> Получатель запретил сообщения или её нет в друзьях.")
            sys.exit(1)
        return payload.get("response")
    print(f"ОШИБКА: не удалось вызвать {method}: {last_err}")
    sys.exit(1)


def choose_index():
    """Каждый час — своя вариация, без повторов пока не пройдёт весь список."""
    hour = int(time.time()) // 3600
    return hour % len(VARIATIONS)


def already_sent_recently(user_id, token):
    """True, если бот уже отправил вариацию в диалог меньше чем 50 минут назад."""
    try:
        history = api_call(
            "messages.getHistory",
            {"peer_id": user_id, "count": 10},
            token=token,
        )
    except SystemExit:
        return False
    now = time.time()
    for m in history.get("items", []):
        if not m.get("out"):
            continue
        if m.get("text", "") in VARIATIONS and (now - m.get("date", 0)) < DEDUP_WINDOW:
            return True
    return False


def send_message(text, user_id, token):
    random_id = random.randint(1, 2 ** 30)
    return api_call(
        "messages.send",
        {"user_id": user_id, "message": text, "random_id": random_id},
        token=token,
    )


def cmd_check(token):
    perms = int(api_call("account.getAppPermissions", {}, token=token))
    has_messages = bool(perms & 4096)
    has_offline = bool(perms & 65536)
    print(f"Права токена: {perms}")
    print(f"  messages (нужно): {'OK' if has_messages else 'НЕТ'}")
    print(f"  offline (бессрочный): {'OK' if has_offline else 'НЕТ'}")
    print("Токен рабочий." if has_messages else "Токен БЕЗ прав на сообщения.")
    sys.exit(0 if has_messages else 1)


def main():
    args = sys.argv[1:]
    config = load_config()
    user_id = int(config["user_id"])

    if "--check" in args:
        cmd_check(get_token())

    idx = choose_index()
    if "--index" in args:
        try:
            idx = int(args[args.index("--index") + 1]) % len(VARIATIONS)
        except (ValueError, IndexError):
            print("ОШИБКА: --index требует номер вариации")
            sys.exit(1)

    text = VARIATIONS[idx]
    stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    print(f"[{stamp}] вариация #{idx + 1}/{len(VARIATIONS)}: {text}")

    if "--dry-run" in args:
        print("(dry-run — ничего не отправлено)")
        return

    token = get_token()

    if "--force" not in args and already_sent_recently(user_id, token):
        print("Вариация уже уходила в диалог недавно — пропускаю (защита от дублей).")
        return

    msg_id = send_message(text, user_id, token)
    print(f"Отправлено! message_id={msg_id}")


if __name__ == "__main__":
    main()
