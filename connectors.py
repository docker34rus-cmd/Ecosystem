"""Коннекторы к внешним сервисам. Новый сервис = новая функция в этом файле."""
import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

import db


def http_json(url, data=None, headers=None, timeout=40):
    body = None if data is None else json.dumps(data).encode()
    headers = dict(headers or {})
    if body:
        headers["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=timeout) as r:
        return json.load(r)


# ---------- 1С (стандартный интерфейс OData) ----------
def sync_1c(cfg):
    url = (cfg["url"].rstrip("/") + "/odata/standard.odata/"
           + urllib.parse.quote(cfg.get("catalog", "Catalog_Контрагенты")) + "?$format=json")
    token = base64.b64encode(f'{cfg["user"]}:{cfg["password"]}'.encode()).decode()
    count = 0
    for row in http_json(url, headers={"Authorization": "Basic " + token})["value"]:
        if row.get("IsFolder") or row.get("DeletionMark"):
            continue
        db.upsert_client("1c", row["Ref_Key"], row["Description"])
        count += 1
    return count


# ---------- CRM с REST API: ответ вида [{"id":..., "name":..., "phone":...}] ----------
def sync_crm(cfg):
    headers = {"Authorization": "Bearer " + cfg["token"]} if cfg.get("token") else {}
    count = 0
    for row in http_json(cfg["url"], headers=headers):
        db.upsert_client("crm", str(row["id"]), row["name"], row.get("phone") or "")
        count += 1
    return count


def sync_all(config):
    result = {}
    for name, func in (("1c", sync_1c), ("crm", sync_crm)):
        cfg = config.get(name, {})
        if not cfg.get("url"):
            result[name] = "не настроено"
            continue
        try:
            result[name] = f"загружено: {func(cfg)}"
        except Exception as e:  # один сбойный сервис не должен ломать остальные
            result[name] = f"ошибка: {e}"
    return result


# ---------- Telegram ----------
def tg(config, method, **params):
    base = config["telegram"].get("api", "https://api.telegram.org")
    try:
        res = http_json(f'{base}/bot{config["telegram"]["token"]}/{method}', params)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Telegram: код {e.code}") from None
    if not res.get("ok"):
        raise RuntimeError(res.get("description", "ошибка Telegram"))
    return res["result"]


HELP = """/task текст — новая задача
/tasks — открытые задачи
/done номер — закрыть задачу
/client имя; телефон — новый клиент
/post 2026-12-20 10:00 текст — пост в канал
/sync — загрузить клиентов из 1С и CRM"""


def handle_command(config, text):
    parts = text.strip().split(maxsplit=1)
    if not parts:
        return HELP
    cmd = parts[0].split("@")[0]
    arg = parts[1].strip() if len(parts) > 1 else ""
    if cmd == "/task" and arg:
        db.add_task(arg)
        return "Задача добавлена"
    if cmd == "/tasks":
        rows, _ = db.run("SELECT * FROM tasks WHERE done=0 ORDER BY id")
        return "\n".join(f'{r["id"]}. {r["title"]}' for r in rows)[:4000] or "Открытых задач нет"
    if cmd == "/done" and arg.isdecimal():
        _, n = db.run("UPDATE tasks SET done=1 WHERE id=?", (int(arg),))
        return "Готово" if n else "Нет такой задачи"
    if cmd == "/client" and arg:
        name, _, phone = arg.partition(";")
        db.add_client(name.strip(), phone.strip())
        return "Клиент добавлен"
    if cmd == "/post":
        p = arg.split(maxsplit=2)
        try:
            when = datetime.strptime(f"{p[0]} {p[1]}", "%Y-%m-%d %H:%M")
            body = p[2]
        except (ValueError, IndexError):
            return "Формат: /post 2026-12-20 10:00 текст"
        db.add_post(body, when.strftime("%Y-%m-%dT%H:%M"))
        return "Пост запланирован"
    if cmd == "/sync":
        return "\n".join(f"{k}: {v}" for k, v in sync_all(config).items())
    return HELP


def handle_update(config, update):
    msg = update.get("message") or {}
    if "text" not in msg or msg["chat"].get("type") != "private":
        return
    user = msg["from"]["id"]
    owner = config["telegram"].get("owner_id")
    if not owner:
        reply = f"Ваш ID: {user}. Впишите его в owner_id в config.json и перезапустите программу."
    elif user != owner:
        return  # посторонним бот не отвечает
    else:
        reply = handle_command(config, msg["text"])
    tg(config, "sendMessage", chat_id=msg["chat"]["id"], text=reply)


def bot_loop(config):
    offset = 0
    while True:
        try:
            for u in tg(config, "getUpdates", offset=offset, timeout=25):
                offset = u["update_id"] + 1
                handle_update(config, u)
        except Exception as e:
            print("Бот:", e)
            time.sleep(5)


def publish_due(config):
    now = datetime.now().strftime("%Y-%m-%dT%H:%M")
    rows, _ = db.run("SELECT * FROM posts WHERE status='planned' AND publish_at<=?", (now,))
    for p in rows:
        # сначала помечаем, чтобы пост не ушёл дважды
        _, n = db.run("UPDATE posts SET status='sending' WHERE id=? AND status='planned'", (p["id"],))
        if not n:
            continue
        try:
            tg(config, "sendMessage", chat_id=config["telegram"]["channel"], text=p["text"])
            db.run("UPDATE posts SET status='sent' WHERE id=?", (p["id"],))
        except Exception as e:
            db.run("UPDATE posts SET status='error', error=? WHERE id=?", (str(e), p["id"]))


def scheduler_loop(config):
    while True:
        try:
            publish_due(config)
        except Exception as e:
            print("Расписание:", e)
        time.sleep(20)
