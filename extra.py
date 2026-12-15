"""Платежи, база знаний и комплекты ГРМ."""
import csv
import io
from datetime import datetime

import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, date TEXT NOT NULL, client TEXT NOT NULL,
  amount INTEGER NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS articles(id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kits(id INTEGER PRIMARY KEY, brand TEXT NOT NULL, model TEXT NOT NULL, engine TEXT NOT NULL,
  years TEXT NOT NULL, article TEXT NOT NULL, contents TEXT NOT NULL, note TEXT NOT NULL);
"""

# раздел: (поля, обязательные поля)
TABLES = {
    "payments": (("date", "client", "amount", "status", "note"), ("date", "client", "amount", "status")),
    "articles": (("title", "body"), ("title", "body")),
    "kits": (("brand", "model", "engine", "years", "article", "contents", "note"), ("brand", "model", "article")),
}
STATUSES = ("Ожидается", "Оплачен", "Отменён")
KIT_HEADERS = ["марка", "модель", "двигатель", "годы", "артикул", "состав", "примечание"]


def rows(name):
    order = {"payments": "date DESC, id DESC", "articles": "title", "kits": "brand, model, engine"}[name]
    result = db.run(f"SELECT * FROM {name} ORDER BY {order}")[0]
    if name == "payments":
        for r in result:
            r["amount"] /= 100
    if name == "kits":  # цена и остаток из 1С по совпадающему артикулу
        goods = {g["article"].casefold(): g for g in db.run("SELECT * FROM goods WHERE article<>''")[0]}
        for r in result:
            g = goods.get(r["article"].casefold())
            r["price"], r["stock"] = (g["price"], g["stock"]) if g else (None, None)
    return result


def save(name, data):
    fields, required = TABLES[name]
    values = {f: str(data.get(f, "")).strip()[:20000] for f in fields}
    empty = [f for f in required if not values[f]]
    if empty:
        raise ValueError("заполните обязательные поля")
    if name == "payments":
        datetime.strptime(values["date"], "%Y-%m-%d")
        amount = float(values["amount"].replace(",", ".").replace(" ", ""))
        if not 0 < amount < 1e12:
            raise ValueError("неверная сумма")
        values["amount"] = round(amount * 100)
        if values["status"] not in STATUSES:
            raise ValueError("неизвестный статус")
    if data.get("id"):
        sets = ",".join(f + "=?" for f in fields)
        db.run(f"UPDATE {name} SET {sets} WHERE id=?", (*values.values(), int(data["id"])))
    else:
        marks = ",".join("?" * len(fields))
        db.run(f"INSERT INTO {name}({','.join(fields)}) VALUES({marks})", tuple(values.values()))


def delete(name, row_id):
    TABLES[name]  # только известные разделы
    db.run(f"DELETE FROM {name} WHERE id=?", (row_id,))


def import_kits(text):
    """CSV из Excel: первая строка с заголовками, разделитель ; или запятая."""
    text = text.lstrip("﻿")
    first = text.split("\n", 1)[0]
    reader = csv.reader(io.StringIO(text), delimiter=";" if ";" in first else ",")
    header = [h.strip().casefold() for h in next(reader, [])]
    if not {"марка", "модель", "артикул"} <= set(header):
        raise ValueError("в первой строке нужны столбцы: Марка, Модель, Артикул")
    fields = TABLES["kits"][0]
    seen = {tuple(r[f] for f in fields) for r in db.run("SELECT * FROM kits")[0]}
    added = skipped = 0
    for line in reader:
        cells = dict(zip(header, (c.strip() for c in line)))
        row = tuple(cells.get(h, "") for h in KIT_HEADERS)
        if row in seen or not (row[0] and row[1] and row[4]):
            skipped += any(row)
            continue
        save("kits", dict(zip(fields, row)))
        seen.add(row)
        added += 1
    return {"added": added, "skipped": skipped}
