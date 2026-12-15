"""Запуск: python app.py"""
import json
import os
import socket
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import access
import avito
import connectors
import db
import extra
import users

FROZEN = getattr(sys, "frozen", False)
BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))  # веб-файлы и пример настроек
ROOT = os.path.dirname(sys.executable) if FROZEN else BASE  # config.json и data.db лежат рядом с программой
STATIC = {"/": ("index.html", "text/html"), "/manifest.json": ("manifest.json", "application/manifest+json"),
          "/icon.svg": ("icon.svg", "image/svg+xml"),
          "/avito.js": ("avito.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"),
          "/extra.js": ("extra.js", "text/javascript")} | {
          f"/icon-{n}.png": (f"icon-{n}.png", "image/png") for n in (180, 192, 512)}


def load_config():
    path = os.path.join(ROOT, "config.json")
    if not os.path.exists(path):
        first_run(path)
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def first_run(path):
    """Первый запуск: создаёт config.json из примера и спрашивает пароль администратора."""
    with open(os.path.join(BASE, "config.example.json"), encoding="utf-8") as f:
        config = json.load(f)
    print("Первый запуск. Придумайте пароль администратора (от 8 символов).")
    while len(config["password"]) < 8:
        config["password"] = input("Пароль: ").strip()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    print("Готово. Логин: admin")


def running(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def make_handler(config):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, data, ctype="application/json"):
            body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype if ctype == "image/png" else ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def user(self):
            """id вошедшего пользователя или None."""
            try:
                name, password = (self.headers.get(h, "").encode("latin-1").decode()
                                  for h in ("X-User", "X-Password"))
            except UnicodeError:
                return None
            uid = users.login(config, name or users.ADMIN, password)
            if uid is None:
                time.sleep(1)  # замедляет подбор пароля
            return uid

        def denied(self, me, method, path):
            """Отправляет отказ, если прав не хватает."""
            need = access.needed(method, path)
            if me == 0 or (need is not None and set(need) <= users.rights(me)):
                return False
            self.reply(403, {"error": "нет доступа к этому разделу"})
            return True

        def do_GET(self):
            if self.path in STATIC:
                name, ctype = STATIC[self.path]
                with open(os.path.join(BASE, "web", name), "rb") as f:
                    return self.reply(200, f.read(), ctype)
            url = urlsplit(self.path)
            if url.path.startswith("/api/x/"):
                me, name = self.user(), url.path[len("/api/x/"):]
                if me is None:
                    return self.reply(401, {"error": "Неверный логин или пароль"})
                if name not in extra.TABLES:
                    return self.reply(404, {"error": "не найдено"})
                if self.denied(me, "GET", url.path):
                    return
                return self.reply(200, extra.rows(name))
            if url.path in ("/api/data", "/api/messages", "/api/avito", "/api/avito/chats",
                            "/api/avito/messages", "/api/avito/leads"):
                me = self.user()
                if me is None:
                    return self.reply(401, {"error": "Неверный логин или пароль"})
                if self.denied(me, "GET", url.path):
                    return
                if url.path.startswith("/api/avito/"):
                    try:
                        if url.path == "/api/avito/leads":
                            return self.reply(200, avito.leads())
                        if url.path == "/api/avito/chats":
                            return self.reply(200, avito.chats(config))
                        chat = parse_qs(url.query).get("chat", [""])[0]
                        return self.reply(200, avito.messages(config, chat))
                    except (ValueError, KeyError, TypeError, RuntimeError) as e:
                        return self.reply(400, {"error": str(e)})
                if url.path == "/api/avito":
                    return self.reply(200, avito.report())
                if url.path == "/api/messages":
                    other = parse_qs(url.query).get("with", [""])[0]
                    if other and not other.isdecimal():
                        return self.reply(400, {"error": "неверный собеседник"})
                    return self.reply(200, users.history(me, int(other) if other else None))
                rights = users.rights(me)
                data = {t: db.run(f"SELECT * FROM {t} ORDER BY id DESC")[0] if t in rights else []
                        for t in ("tasks", "clients", "posts")}
                if "tasks_all" not in rights:
                    data["tasks"] = [t for t in data["tasks"] if t["assignee"] == me]
                data.update(layout=load_layout(me), users=users.everyone(me == 0), me=me, access=sorted(rights))
                return self.reply(200, data)
            self.reply(404, {"error": "не найдено"})

        def do_POST(self):
            me = self.user()
            if me is None:
                return self.reply(401, {"error": "Неверный логин или пароль"})
            if self.denied(me, "POST", self.path):
                return
            try:
                size = int(self.headers.get("Content-Length") or 0)
                if not 0 <= size <= (5_000_000 if self.path == "/api/x/kits/import" else 100_000):
                    raise ValueError("слишком большой запрос")
                d = json.loads(self.rfile.read(size) or b"{}")
                if self.path.startswith("/api/x/"):
                    name, _, action = self.path[len("/api/x/"):].partition("/")
                    if name not in extra.TABLES:
                        return self.reply(404, {"error": "не найдено"})
                    if action == "delete":
                        extra.delete(name, int(d["id"]))
                    elif action == "import" and name == "kits":
                        return self.reply(200, extra.import_kits(str(d["csv"])))
                    elif not action:
                        extra.save(name, d)
                    else:
                        return self.reply(404, {"error": "не найдено"})
                elif self.path == "/api/tasks":
                    who, due = d.get("assignee"), str(d.get("due", ""))
                    who = None if who in (None, "") else int(who)
                    if "tasks_all" not in users.rights(me):
                        who = me  # без доступа ко всем задачам можно ставить только себе
                    if who is not None and who not in [u["id"] for u in users.everyone()]:
                        raise ValueError("нет такого сотрудника")
                    if due:
                        datetime.strptime(due, "%Y-%m-%d")
                    db.add_task(required(d, "title"), who, due)
                elif self.path == "/api/done":
                    if "tasks_all" in users.rights(me):
                        db.run("UPDATE tasks SET done=1-done WHERE id=?", (int(d["id"]),))
                    else:
                        db.run("UPDATE tasks SET done=1-done WHERE id=? AND assignee=?", (int(d["id"]), me))
                elif self.path == "/api/clients":
                    db.add_client(required(d, "name"), str(d.get("phone", "")))
                elif self.path == "/api/posts":
                    when = datetime.strptime(required(d, "publish_at"), "%Y-%m-%dT%H:%M")
                    db.add_post(required(d, "text"), when.strftime("%Y-%m-%dT%H:%M"))
                elif self.path == "/api/layout":
                    layout = [{"id": str(w["id"]), "on": bool(w["on"])} for w in d["layout"]]
                    db.run("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (f"layout:{me}", json.dumps(layout)))
                elif self.path == "/api/messages":
                    to = d.get("to")
                    users.send(me, None if to in (None, "") else int(to), required(d, "text"))
                elif self.path == "/api/users/access":
                    users.set_rights(int(d["id"]), d["access"])
                elif self.path in ("/api/users", "/api/users/delete"):
                    if self.path == "/api/users":
                        users.save(required(d, "name"), str(d.get("password", "")))
                    else:
                        users.delete(int(d["id"]))
                elif self.path == "/api/avito/sync":
                    return self.reply(200, avito.sync(config))
                elif self.path == "/api/avito/link":
                    avito.link(int(d["id"]), str(d.get("ref") or ""))
                elif self.path == "/api/avito/send":
                    avito.send(config, str(d["chat"]), required(d, "text"))
                elif self.path in ("/api/avito/price", "/api/avito/quantity"):
                    func = avito.set_price if self.path.endswith("price") else avito.set_quantity
                    func(config, int(d["id"]), int(d["value"]))
                elif self.path == "/api/avito/leads":
                    avito.add_lead(required(d, "client"), str(d.get("ad", "")))
                elif self.path == "/api/avito/lead":
                    avito.save_lead(str(d["chat"]), str(d["stage"]), str(d.get("note", "")))
                elif self.path == "/api/sync":
                    return self.reply(200, connectors.sync_all(config))
                else:
                    return self.reply(404, {"error": "не найдено"})
            except (ValueError, KeyError, TypeError, AttributeError, RuntimeError) as e:
                return self.reply(400, {"error": str(e)})
            self.reply(200, {"ok": True})

        def log_message(self, *args):
            pass

    return Handler


def load_layout(me):
    rows, _ = db.run("SELECT value FROM settings WHERE key=?", (f"layout:{me}",))
    if not rows and me == 0:  # настройка из прошлой версии
        rows, _ = db.run("SELECT value FROM settings WHERE key='layout'")
    return json.loads(rows[0]["value"]) if rows else []


def required(d, key):
    value = str(d.get(key, "")).strip()
    if not value:
        raise ValueError("пустое поле: " + key)
    return value


def main():
    config = load_config()
    if len(config.get("password", "")) < 8:
        sys.exit("Задайте в config.json пароль не короче 8 символов.")
    db.init()
    host, port = config.get("host", "127.0.0.1"), config.get("port", 8000)
    address = f"http://localhost:{port}"
    if running(port):
        print(f"Порт {port} уже занят: возможно, программа уже запущена. Открываю {address}")
        if "--open" in sys.argv:
            webbrowser.open(address)
        return
    server = ThreadingHTTPServer((host, port), make_handler(config))
    t = config.get("telegram", {})
    if t.get("token"):
        threading.Thread(target=connectors.bot_loop, args=(config,), daemon=True).start()
        if t.get("channel"):
            threading.Thread(target=connectors.scheduler_loop, args=(config,), daemon=True).start()
    print(f"Открывайте {address}. Не закрывайте это окно, пока пользуетесь программой.")
    if "--open" in sys.argv:
        webbrowser.open(address)
    server.serve_forever()


if __name__ == "__main__":
    main()
