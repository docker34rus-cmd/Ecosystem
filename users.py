"""Пользователи и сообщения. Администратор (admin) входит с паролем из config.json, его id = 0."""
import hashlib
import hmac
import json
import os
from datetime import datetime

import access
import db

ADMIN = "admin"


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)


def login(config, name, password):
    """Возвращает id пользователя или None."""
    if name == ADMIN:
        return 0 if hmac.compare_digest(password.encode(), config["password"].encode()) else None
    rows, _ = db.run("SELECT * FROM users WHERE name=?", (name,))
    if rows and hmac.compare_digest(_hash(password, rows[0]["salt"]), rows[0]["hash"]):
        return rows[0]["id"]
    return None


def save(name, password):
    """Создаёт пользователя или меняет ему пароль."""
    if name.lower() == ADMIN or len(name) > 40:
        raise ValueError("такое имя использовать нельзя")
    if len(password) < 8:
        raise ValueError("пароль не короче 8 символов")
    salt = os.urandom(16)
    db.run("""INSERT INTO users(name, salt, hash, access) VALUES(?,?,?,?)
              ON CONFLICT(name) DO UPDATE SET salt=excluded.salt, hash=excluded.hash""",
           (name, salt, _hash(password, salt), json.dumps(access.NEW_USER)))


def delete(user_id):
    db.run("DELETE FROM users WHERE id=?", (user_id,))


def rights(user_id):
    """Что разрешено пользователю. Читается из базы при каждом запросе, поэтому меняется сразу."""
    if user_id == 0:
        return set(access.SECTIONS)
    rows, _ = db.run("SELECT access FROM users WHERE id=?", (user_id,))
    if not rows:
        return set()
    return set(access.OLD_USER if rows[0]["access"] is None else json.loads(rows[0]["access"]))


def set_rights(user_id, sections):
    if not isinstance(sections, list) or any(s not in access.SECTIONS for s in sections):
        raise ValueError("неизвестный раздел")
    db.run("UPDATE users SET access=? WHERE id=?", (json.dumps(sections), user_id))


def everyone(with_rights=False):
    rows, _ = db.run("SELECT id, name FROM users ORDER BY name")
    if with_rights:
        for r in rows:
            r["access"] = sorted(rights(r["id"]))
    return [{"id": 0, "name": ADMIN}] + rows


def send(sender, recipient, text):
    """recipient=None означает общий чат."""
    if recipient is not None and recipient not in [u["id"] for u in everyone()]:
        raise ValueError("нет такого пользователя")
    if len(text) > 4000:
        raise ValueError("слишком длинное сообщение")
    db.run("INSERT INTO messages(sender, recipient, text, created) VALUES(?,?,?,?)",
           (sender, recipient, text, datetime.now().strftime("%d.%m %H:%M")))


def history(me, other):
    """Последние 200 сообщений общего чата (other=None) или личной переписки me и other."""
    if other is None:
        where, args = "m.recipient IS NULL", ()
    else:
        where = "(m.sender=? AND m.recipient=?) OR (m.sender=? AND m.recipient=?)"
        args = (me, other, other, me)
    rows, _ = db.run(f"""SELECT m.id, m.text, m.created,
          CASE WHEN m.sender=0 THEN '{ADMIN}' ELSE COALESCE(u.name, 'удалённый пользователь') END AS author
        FROM messages m LEFT JOIN users u ON u.id=m.sender WHERE {where} ORDER BY m.id DESC LIMIT 200""", args)
    return rows
