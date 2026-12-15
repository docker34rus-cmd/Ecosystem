"""Общая база данных (SQLite) для сайта, бота и коннекторов."""
import os
import sys
import sqlite3

PATH = os.environ.get("ECO_DB", os.path.join(os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__)), "data.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS clients(id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'manual', external_id TEXT, UNIQUE(source, external_id));
CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY, text TEXT NOT NULL, publish_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'planned', error TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
  salt BLOB NOT NULL, hash BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, sender INTEGER NOT NULL, recipient INTEGER,
  text TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def run(sql, args=()):
    """Выполняет запрос. Возвращает (строки, число изменённых строк)."""
    con = sqlite3.connect(PATH, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:
            cur = con.execute(sql, args)
            return [dict(r) for r in cur.fetchall()], cur.rowcount
    finally:
        con.close()


def init():
    con = sqlite3.connect(PATH)
    con.executescript(SCHEMA)
    import avito
    con.executescript(avito.SCHEMA)
    import extra
    con.executescript(extra.SCHEMA)
    have = [c[1] for c in con.execute("PRAGMA table_info(tasks)")]
    for column, kind in (("assignee", "INTEGER"), ("due", "TEXT NOT NULL DEFAULT ''")):
        if column not in have:  # база от прошлой версии
            con.execute(f"ALTER TABLE tasks ADD COLUMN {column} {kind}")
    if "access" not in [c[1] for c in con.execute("PRAGMA table_info(users)")]:
        con.execute("ALTER TABLE users ADD COLUMN access TEXT")
    con.commit()
    con.close()


def add_task(title, assignee=None, due=""):
    run("INSERT INTO tasks(title, assignee, due) VALUES(?,?,?)", (title, assignee, due))


def add_client(name, phone=""):
    run("INSERT INTO clients(name, phone) VALUES(?,?)", (name, phone))


def add_post(text, publish_at):
    run("INSERT INTO posts(text, publish_at) VALUES(?,?)", (text, publish_at))


def upsert_client(source, external_id, name, phone=""):
    run("""INSERT INTO clients(name, phone, source, external_id) VALUES(?,?,?,?)
           ON CONFLICT(source, external_id) DO UPDATE SET name=excluded.name,
           phone=CASE WHEN excluded.phone='' THEN clients.phone ELSE excluded.phone END""",
        (name, phone, source, external_id))
