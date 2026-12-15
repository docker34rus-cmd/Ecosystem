"""Связка товаров 1С с объявлениями Авито. Только чтение: ни в 1С, ни на Авито ничего не меняется."""
import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS goods(ref TEXT PRIMARY KEY, article TEXT NOT NULL, name TEXT NOT NULL,
  price REAL, stock REAL);
CREATE TABLE IF NOT EXISTS ads(id INTEGER PRIMARY KEY, title TEXT NOT NULL, price REAL, url TEXT NOT NULL,
  active INTEGER NOT NULL, good_ref TEXT);
CREATE TABLE IF NOT EXISTS ad_stock(id INTEGER PRIMARY KEY, quantity INTEGER);
CREATE TABLE IF NOT EXISTS leads(chat_id TEXT PRIMARY KEY, client TEXT NOT NULL, ad TEXT NOT NULL,
  last TEXT NOT NULL DEFAULT '', stage TEXT NOT NULL DEFAULT 'Новый', note TEXT NOT NULL DEFAULT '',
  updated INTEGER NOT NULL DEFAULT 0);
"""


def _json(url, headers=None, form=None):
    body = urllib.parse.urlencode(form).encode() if form else None
    with urllib.request.urlopen(urllib.request.Request(url, body, headers or {}), timeout=60) as r:
        return json.load(r)


STAGES = ["Новый", "В работе", "Договорились", "Продано", "Отказ"]
_cache = {}


def api(config, path, body=None, method=None):
    """Запрос к API Авито. {user} в пути заменяется на номер вашего аккаунта."""
    cfg = config.get("avito", {})
    if not cfg.get("client_id"):
        raise RuntimeError("Авито не настроен: заполните раздел avito в config.json")
    base = cfg.get("api", "https://api.avito.ru")
    key = (base, cfg["client_id"])
    try:
        token, expires = _cache.get(key, ("", 0))
        if time.time() > expires:
            r = _json(base + "/token", form={"grant_type": "client_credentials", "client_id": cfg["client_id"],
                                             "client_secret": cfg["client_secret"]})
            token = r["access_token"]
            _cache[key] = (token, time.time() + r.get("expires_in", 3600) - 60)
        headers = {"Authorization": "Bearer " + token}
        if "{user}" in path:
            if key + ("user",) not in _cache:
                _cache[key + ("user",)] = _json(base + "/core/v1/accounts/self", headers)["id"]
            path = path.replace("{user}", str(_cache[key + ("user",)]))
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(base + path, data, headers, method=method)
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        hint = ". Проверьте подписку и права доступа к этому разделу API" if e.code in (402, 403) else ""
        raise RuntimeError(f"Авито ответил с кодом {e.code}{hint}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(f"нет связи с Авито: {e}") from None


def chats(config):
    """Список чатов. Заодно заводит в CRM карточку на каждый новый чат."""
    rows = api(config, "/messenger/v2/accounts/{user}/chats?limit=100")["chats"]
    me = _cache[(config["avito"].get("api", "https://api.avito.ru"), config["avito"]["client_id"], "user")]
    result = []
    for c in rows:
        client = next((u.get("name") for u in c.get("users", []) if u.get("id") != me), None) or "Без имени"
        ad = ((c.get("context") or {}).get("value") or {}).get("title") or ""
        message = c.get("last_message") or {}
        last = (message.get("content") or {}).get("text") or ""
        db.run("""INSERT INTO leads(chat_id, client, ad, last, updated) VALUES(?,?,?,?,?)
                  ON CONFLICT(chat_id) DO UPDATE SET client=excluded.client, ad=excluded.ad,
                  last=excluded.last, updated=excluded.updated""",
               (c["id"], client, ad, last, message.get("created") or c.get("created") or 0))
        result.append({"id": c["id"], "client": client, "ad": ad, "last": last})
    return result


def _chat(chat_id):
    if not re.fullmatch(r"[\w~.-]+", chat_id or "") or set(chat_id) == {"."}:
        raise ValueError("неверный номер чата")
    return chat_id


def messages(config, chat_id):
    r = api(config, "/messenger/v3/accounts/{user}/chats/" + _chat(chat_id) + "/messages/?limit=100")
    rows = r if isinstance(r, list) else r["messages"]
    return [{"out": m.get("direction") == "out", "created": m.get("created", 0),
             "text": (m.get("content") or {}).get("text") or "[вложение: откройте в Авито]"}
            for m in sorted(rows, key=lambda m: m.get("created", 0))]


def send(config, chat_id, text):
    if len(text) > 1000:
        raise ValueError("сообщение длиннее 1000 знаков")
    api(config, "/messenger/v1/accounts/{user}/chats/" + _chat(chat_id) + "/messages",
        {"type": "text", "message": {"text": text}})


def set_price(config, ad_id, price):
    if price <= 0:
        raise ValueError("цена должна быть больше нуля")
    r = api(config, f"/core/v1/items/{ad_id}/update_price", {"price": price})
    if not r.get("result", {}).get("success"):
        raise RuntimeError("Авито не принял новую цену")
    db.run("UPDATE ads SET price=? WHERE id=?", (price, ad_id))


def set_quantity(config, ad_id, quantity):
    if quantity < 0:
        raise ValueError("остаток не может быть отрицательным")
    r = api(config, "/stock-management/1/stocks", {"stocks": [{"item_id": ad_id, "quantity": quantity}]}, "PUT")
    row = r["stocks"][0]
    if not row.get("success"):
        raise RuntimeError("Авито не принял остаток: " + "; ".join(row.get("errors") or []))
    db.run("INSERT OR REPLACE INTO ad_stock VALUES(?,?)", (ad_id, quantity))


def load_quantities(config, ids):
    """Остатки есть не у всех объявлений, поэтому ошибка здесь не мешает загрузке остального."""
    try:
        for i in range(0, len(ids), 10):
            for row in api(config, "/stock-management/1/info", {"item_ids": ids[i:i + 10]})["stocks"]:
                db.run("INSERT OR REPLACE INTO ad_stock VALUES(?,?)", (row["item_id"], row.get("quantity")))
    except (RuntimeError, KeyError):
        pass


def leads():
    return {"stages": STAGES, "leads": db.run("SELECT * FROM leads ORDER BY updated DESC")[0]}


def add_lead(client, ad):
    db.run("INSERT INTO leads(chat_id, client, ad, updated) VALUES(?,?,?,?)",
           ("manual-" + uuid.uuid4().hex, client, ad, int(time.time())))


def save_lead(chat_id, stage, note):
    if stage not in STAGES:
        raise ValueError("неизвестный этап")
    db.run("UPDATE leads SET stage=?, note=? WHERE chat_id=?", (stage, note[:2000], chat_id))


def _odata(cfg, resource):
    path, _, query = resource.partition("?")
    query = (query + "&" if query else "") + "$format=json"
    url = (cfg["url"].rstrip("/") + "/odata/standard.odata/" + urllib.parse.quote(path, safe="/()")
           + "?" + urllib.parse.quote(query, safe="=&$'"))
    token = base64.b64encode(f'{cfg["user"]}:{cfg["password"]}'.encode()).decode()
    return _json(url, {"Authorization": "Basic " + token})["value"]


def _values(cfg, spec, combine):
    """Цены или остатки: {ключ номенклатуры: значение}. Регистры зависят от конфигурации 1С."""
    if not spec or not spec.get("resource"):
        return {}
    found = {}
    for row in _odata(cfg, spec["resource"]):
        found.setdefault(row[spec.get("key", "Номенклатура_Key")], []).append(float(row[spec["value"]]))
    return {k: combine(v) for k, v in found.items()}


def load_goods(cfg):
    prices = _values(cfg, cfg.get("prices"), lambda v: v[0] if len(set(v)) == 1 else None)  # разные цены не угадываем
    stock = _values(cfg, cfg.get("stock"), sum)
    rows = _odata(cfg, cfg.get("goods", "Catalog_Номенклатура"))
    goods = [(r["Ref_Key"], str(r.get("Артикул") or "").strip(), r["Description"], prices.get(r["Ref_Key"]),
              stock.get(r["Ref_Key"], 0 if cfg.get("stock", {}).get("resource") else None))
             for r in rows if not r.get("IsFolder") and not r.get("DeletionMark")]
    db.run("DELETE FROM goods")
    for g in goods:
        db.run("INSERT INTO goods VALUES(?,?,?,?,?)", g)
    return len(goods)


def load_ads(config):
    ads, page = [], 1
    while True:
        rows = api(config, f"/core/v1/items?per_page=100&page={page}&status=active")["resources"]
        ads += rows
        if len(rows) < 100:
            break
        page += 1
    db.run("UPDATE ads SET active=0")
    for a in ads:
        db.run("""INSERT INTO ads(id, title, price, url, active) VALUES(?,?,?,?,1)
                  ON CONFLICT(id) DO UPDATE SET title=excluded.title, price=excluded.price,
                  url=excluded.url, active=1""", (a["id"], a["title"], a.get("price"), a.get("url") or ""))
    load_quantities(config, [a["id"] for a in ads])
    return len(ads)


def auto_link():
    """Связывает, только если совпадение единственное: артикул в заголовке или одинаковое название."""
    goods = db.run("SELECT * FROM goods")[0]
    for ad in db.run("SELECT * FROM ads WHERE good_ref IS NULL")[0]:
        title = ad["title"].casefold()
        found = [g for g in goods if len(g["article"]) >= 4
                 and re.search(rf"(?<![\w-]){re.escape(g['article'].casefold())}(?![\w-])", title)]
        found = found or [g for g in goods if g["name"].casefold() == title]
        if len(found) == 1:
            link(ad["id"], found[0]["ref"])


def link(ad_id, ref):
    db.run("UPDATE ads SET good_ref=? WHERE id=?", (ref or None, ad_id))


def sync(config):
    result = {}
    for name, key, func in (("1С", "1c", load_goods), ("Авито", "avito", load_ads)):
        cfg = config.get(key, {})
        if not cfg.get("url" if key == "1c" else "client_id"):
            result[name] = "не настроено"
            continue
        try:
            result[name] = f"загружено: {func(config if key == 'avito' else cfg)}"
        except Exception as e:
            result[name] = f"ошибка: {e}"
    auto_link()
    return result


def report():
    ads = db.run("""SELECT a.*, g.name, g.article, g.price AS price_1c, g.stock, s.quantity FROM ads a
                    LEFT JOIN goods g ON g.ref=a.good_ref LEFT JOIN ad_stock s ON s.id=a.id WHERE a.active=1 ORDER BY a.title""")[0]
    for a in ads:
        problems = []
        if a["name"] is None:
            problems.append("не связано с товаром")
        else:
            if a["stock"] is not None and a["stock"] <= 0:
                problems.append("нет в наличии")
            if a["price_1c"] is not None and a["price"] != a["price_1c"]:
                problems.append("цена отличается")
            if a["stock"] is None:
                problems.append("остаток не загружен")
            if a["price_1c"] is None:
                problems.append("цена из 1С не загружена")
        a["problems"] = problems
    ads.sort(key=lambda a: not a["problems"])
    return {"ads": ads, "goods": db.run("SELECT ref, article, name FROM goods ORDER BY name")[0]}
