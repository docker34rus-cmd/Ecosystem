"""Кто что может. Всё, чего нет в правилах ниже, разрешено только администратору."""

SECTIONS = ["dash", "tasks", "tasks_all", "clients", "posts", "chat", "avito", "avito_edit",
            "payments", "articles", "kits"]
NEW_USER = ["dash", "tasks", "chat", "articles", "kits"]
# сотрудники, созданные до появления доступов, видят то же, что и раньше
OLD_USER = ["dash", "tasks", "tasks_all", "clients", "posts", "chat", "avito", "articles", "kits"]


def needed(method, path):
    """Какие права нужны для запроса: список, [] (любой вошедший) или None (только администратор)."""
    parts = path.strip("/").split("/")[1:]  # без "api"
    head, rest = (parts[0], parts[1:]) if parts else ("", [])
    if head == "x" and rest:
        return None if rest[-1] == "delete" else [rest[0]]
    if head == "avito":
        return ["avito", "avito_edit"] if rest[:1] in (["price"], ["quantity"]) else ["avito"]
    if head == "messages" and not rest:
        return ["chat"]
    if method == "GET":
        return [] if (head, rest) == ("data", []) else None
    simple = {"tasks": "tasks", "done": "tasks", "clients": "clients", "sync": "clients",
              "posts": "posts", "layout": "dash"}
    return [simple[head]] if head in simple and not rest else None
