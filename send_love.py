#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ежедневные сообщения Лизе по расписанию (время московское, UTC+3):

  «Люблю тебя» (вариации):  9:30, 13:30, 15:30, 19:30, 23:30
  Комплименты (причины):   10:00, 14:00, 18:00, 22:00

Использование:
    python send_love.py                # обычный запуск (по расписанию)
    python send_love.py --dry-run      # показать текст, не отправлять
    python send_love.py --check        # проверить права токена
    python send_love.py --force        # отправить сразу, минуя проверку слота
    python send_love.py --mode reason  # выбрать режим (love / reason)
    python send_love.py --index 5      # вариация №5 текущего режима
"""

import datetime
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
from reasons import REASONS  # noqa: E402

API_BASE = "https://api.vk.com/method/"
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
DEDUP_WINDOW = 3000  # не повторять текст, если он уже уходил меньше чем 50 минут назад
SLOT_TOLERANCE_MIN = 15  # GitHub может запускать с опозданием — принимаем до 15 минут

# Слоты по Москве: (час, минута) -> режим
SLOTS = [
    ((9, 30), "love"),
    ((10, 0), "reason"),
    ((13, 30), "love"),
    ((14, 0), "reason"),
    ((15, 30), "love"),
    ((18, 0), "reason"),
    ((19, 30), "love"),
    ((22, 0), "reason"),
    ((23, 30), "love"),
]

BANKS = {"love": VARIATIONS, "reason": REASONS}
MODE_NAMES = {"love": "«люблю тебя»", "reason": "комплимент"}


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


def msk_now():
    """Текущее время по Москве (UTC+3)."""
    return datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)


def current_mode():
    """Какой режим должен работать сейчас. None — сейчас не время слота."""
    now = msk_now()
    now_min = now.hour * 60 + now.minute
    for (h, m), mode in SLOTS:
        slot_min = h * 60 + m
        if slot_min <= now_min < slot_min + SLOT_TOLERANCE_MIN:
            return mode
    return None


def choose_index(bank):
    """Каждый слот — своя текстовая позиция, без повторов пока не пройдёт список."""
    hour = int(time.time()) // 3600
    return hour % len(bank)


def already_sent_recently(user_id, token, bank_set):
    """True, если текст ЭТОГО банка уже уходил в диалог меньше чем 50 минут назад."""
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
        if m.get("text", "") in bank_set and (now - m.get("date", 0)) < DEDUP_WINDOW:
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

    manual = "--force" in args or "--mode" in args

    mode = current_mode()
    if "--mode" in args:
        try:
            mode = args[args.index("--mode") + 1]
        except IndexError:
            mode = None
        if mode not in BANKS:
            print("ОШИБКА: --mode принимает love или reason")
            sys.exit(1)

    if mode is None:
        if not manual:
            slots = ", ".join(
                f"{h:02d}:{m:02d}" for (h, m), _ in SLOTS
            )
            print(f"Сейчас не время слота. Слоты (МСК): {slots}.")
            print("Для теста: --force или --mode love|reason")
            return
        mode = "love"

    bank = BANKS[mode]

    idx = choose_index(bank)
    if "--index" in args:
        try:
            idx = int(args[args.index("--index") + 1]) % len(bank)
        except (ValueError, IndexError):
            print("ОШИБКА: --index требует номер текста")
            sys.exit(1)

    text = bank[idx]
    stamp = msk_now().strftime("%Y-%m-%d %H:%M МСК")
    print(f"[{stamp}] режим={MODE_NAMES[mode]} №{idx + 1}/{len(bank)}: {text}")

    if "--dry-run" in args:
        print("(dry-run — ничего не отправлено)")
        return

    token = get_token()

    if not manual and already_sent_recently(user_id, token, set(bank)):
        print("Этот текст уже уходил недавно — пропускаю (защита от дублей).")
        return

    msg_id = send_message(text, user_id, token)
    print(f"Отправлено! message_id={msg_id}")


if __name__ == "__main__":
    main()
