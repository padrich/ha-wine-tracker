"""Collection Tracker - one inventory app for any kind of collection.

Categories and their fields live in the database and are edited in the UI.
An item stores its name, quantity and photo as columns and everything else in
a JSON object keyed by the category's fields.
"""
import base64
import csv
import io
import json
import os
import re
import sqlite3
import time
import uuid
import zipfile
from datetime import date, datetime, timedelta

from flask import Flask, Response, g, jsonify, render_template, request, send_from_directory
from werkzeug.exceptions import HTTPException

import ai
from catalog import CATEGORY_ICONS, FIELD_TYPES, TEMPLATES, coerce, item_status

APP_VERSION = "1.0.0"
OPTIONS_PATH = os.environ.get("OPTIONS_PATH", "/data/options.json")
DATA_DIR = os.environ.get("DATA_DIR") or (
    "/share/collection-tracker" if os.path.isdir("/share")
    else os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))

DEFAULT_OPTIONS = {
    "currency": "CHF",
    "ai_provider": "none",
    "anthropic_model": "claude-opus-5-6",
    "ollama_host": "http://localhost:11434",
}
OPTION_KEYS = """currency ai_provider anthropic_api_key anthropic_model openai_api_key openai_model
openrouter_api_key openrouter_model ollama_host ollama_model minimax_api_key minimax_model
mistral_api_key mistral_model openai_compatible_base_url openai_compatible_api_key
openai_compatible_model""".split()

MAX_IMAGE_PX = 1800
IMAGE_NAME = re.compile(r"[0-9a-f]{32}\.(jpg|png|webp)")
FIELD_KEY = re.compile(r"[a-z0-9_]{1,40}")
COLOR = re.compile(r"#[0-9a-fA-F]{6}")
TRASH_DAYS = 30

app = Flask(__name__)
app.json.sort_keys = False
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024 * 1024


def load_options():
    """Add-on options; environment variables (upper-case key) win."""
    opts = dict(DEFAULT_OPTIONS)
    try:
        with open(OPTIONS_PATH, encoding="utf-8") as fh:
            stored = json.load(fh)
    except (OSError, ValueError):
        stored = {}
    for key in OPTION_KEYS:
        value = os.environ.get(key.upper()) or stored.get(key)
        if value:
            opts[key] = str(value).strip()
    return opts


# ── Database ─────────────────────────────────────────────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS categories (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    uid        TEXT NOT NULL UNIQUE,
    name       TEXT NOT NULL,
    icon       TEXT NOT NULL,
    color      TEXT NOT NULL,
    unit_one   TEXT NOT NULL,
    unit_many  TEXT NOT NULL,
    name_label TEXT NOT NULL,
    warn_days  INTEGER NOT NULL,
    fields     TEXT NOT NULL,
    position   INTEGER NOT NULL DEFAULT 0,
    deleted    TEXT
);
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    uid         TEXT NOT NULL UNIQUE,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    quantity    INTEGER NOT NULL DEFAULT 1,
    image       TEXT,
    data        TEXT NOT NULL,
    added       TEXT NOT NULL,
    deleted     TEXT
);
CREATE INDEX IF NOT EXISTS items_category ON items(category_id);
CREATE TABLE IF NOT EXISTS timeline (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id     INTEGER NOT NULL,
    category_id INTEGER NOT NULL,
    item_name   TEXT NOT NULL,
    action      TEXT NOT NULL,
    quantity    INTEGER NOT NULL,
    timestamp   TEXT NOT NULL
);
"""


def upload_dir():
    return os.path.join(DATA_DIR, "uploads")


def connect():
    db = sqlite3.connect(os.path.join(DATA_DIR, "collection.db"), timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db():
    os.makedirs(upload_dir(), exist_ok=True)
    db = connect()
    with db:
        db.executescript(SCHEMA)
    db.close()


def cleanup():
    """Empty the trash and delete photos nothing refers to any more."""
    limit = (datetime.now() - timedelta(days=TRASH_DAYS)).isoformat()
    db = connect()
    with db:
        db.execute("DELETE FROM categories WHERE deleted < ?", (limit,))
        db.execute("DELETE FROM items WHERE deleted < ?", (limit,))
        used = {r[0] for r in db.execute("SELECT image FROM items WHERE image IS NOT NULL")}
    db.close()
    for name in os.listdir(upload_dir()):
        path = os.path.join(upload_dir(), name)
        # Fresh files may belong to a form that is still open.
        if IMAGE_NAME.fullmatch(name) and name not in used and os.path.getmtime(path) < time.time() - 86400:
            os.remove(path)


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def close_db(_exc=None):
    db = g.pop("db", None)
    if db:
        db.close()


# ── Requests & errors ────────────────────────────────────────────────────────

class ApiError(Exception):
    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.message, self.status, self.extra = message, status, extra


@app.errorhandler(ApiError)
def handle_api_error(e):
    return jsonify(error=e.message, **e.extra), e.status


@app.errorhandler(HTTPException)
def handle_http_error(e):
    return jsonify(error=e.description), e.code


@app.before_request
def require_app_header():
    """Other websites cannot send this header, which blocks cross-site writes."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("X-Requested-With") != "fetch":
        raise ApiError("Ungültige Anfrage", 403)


def body():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("Ungültige Anfrage")
    return payload


def clean_text(value, label, limit=100, required=True):
    text = value.strip() if isinstance(value, str) else ""
    if required and not text:
        raise ApiError(f"{label} fehlt")
    if len(text) > limit:
        raise ApiError(f"{label} ist zu lang (max. {limit} Zeichen)")
    return text


def clean_int(value, label, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ApiError(f"{label}: ganze Zahl von {low} bis {high} erwartet")
    return value


# ── Categories ───────────────────────────────────────────────────────────────

def clean_fields(raw):
    if not isinstance(raw, list) or len(raw) > 100:
        raise ApiError("Ungültige Felder")
    fields, keys = [], set()
    for entry in raw:
        if not isinstance(entry, dict):
            raise ApiError("Ungültige Felder")
        label = clean_text(entry.get("label"), "Feldname")
        if entry.get("type") not in FIELD_TYPES:
            raise ApiError(f"Feld «{label}»: unbekannter Typ")
        key = entry.get("key") or f"f_{uuid.uuid4().hex[:10]}"
        if not isinstance(key, str) or not FIELD_KEY.fullmatch(key) or key in keys:
            raise ApiError(f"Feld «{label}»: ungültiger Schlüssel")
        keys.add(key)
        options = entry.get("options") or []
        if not isinstance(options, list) or len(options) > 300:
            raise ApiError(f"Feld «{label}»: ungültige Auswahl")
        options = [clean_text(o, "Auswahlwert") for o in options]
        if entry["type"] == "select" and not options:
            raise ApiError(f"Feld «{label}»: mindestens ein Auswahlwert nötig")
        fields.append({
            "key": key, "label": label, "type": entry["type"],
            "options": list(dict.fromkeys(options)),
            "unit": clean_text(entry.get("unit"), "Einheit", 20, required=False),
            "card": bool(entry.get("card")), "filter": bool(entry.get("filter")),
            "hidden": bool(entry.get("hidden")),
        })
    return fields


def clean_category(raw):
    icon, color = raw.get("icon"), raw.get("color")
    if icon not in CATEGORY_ICONS:
        raise ApiError("Unbekanntes Symbol")
    if not isinstance(color, str) or not COLOR.fullmatch(color):
        raise ApiError("Ungültige Farbe")
    return {
        "name": clean_text(raw.get("name"), "Name der Kategorie"),
        "icon": icon,
        "color": color,
        "unit_one": clean_text(raw.get("unit_one"), "Einheit (Einzahl)", 30),
        "unit_many": clean_text(raw.get("unit_many"), "Einheit (Mehrzahl)", 30),
        "name_label": clean_text(raw.get("name_label"), "Bezeichnung des Namensfelds", 60),
        "warn_days": clean_int(raw.get("warn_days"), "Vorwarnzeit", 0, 3650),
        "fields": clean_fields(raw.get("fields")),
    }


def category_dict(row):
    d = dict(row)
    d["fields"] = json.loads(d["fields"])
    d.pop("deleted")
    return d


def get_category(category_id):
    row = get_db().execute(
        "SELECT * FROM categories WHERE id=? AND deleted IS NULL", (category_id,)).fetchone()
    if not row:
        raise ApiError("Kategorie nicht gefunden", 404)
    return category_dict(row)


def all_categories(db):
    return [category_dict(r) for r in db.execute(
        "SELECT * FROM categories WHERE deleted IS NULL ORDER BY position, id")]


def item_dict(row, category):
    data = json.loads(row["data"])
    return {
        "id": row["id"], "category_id": row["category_id"], "name": row["name"],
        "quantity": row["quantity"], "image": row["image"], "added": row["added"], "data": data,
        "status": item_status(category["fields"], data, row["quantity"], category["warn_days"]),
    }


def items_of(db, category):
    return [item_dict(r, category) for r in db.execute(
        "SELECT * FROM items WHERE category_id=? AND deleted IS NULL ORDER BY name COLLATE NOCASE, id",
        (category["id"],))]


def insert_category(db, values, uid=None):
    position = db.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM categories").fetchone()[0]
    row = {**values, "fields": json.dumps(values["fields"], ensure_ascii=False),
           "uid": uid or uuid.uuid4().hex, "position": position}
    return db.execute(
        f"INSERT INTO categories ({','.join(row)}) VALUES ({','.join('?' * len(row))})",
        list(row.values())).lastrowid


@app.get("/")
def index():
    return render_template("index.html", version=APP_VERSION)


@app.get("/api/state")
def api_state():
    db, opts = get_db(), load_options()
    categories = all_categories(db)
    for category in categories:
        items = items_of(db, category)
        category["item_count"] = len(items)
        category["quantity"] = sum(i["quantity"] for i in items)
        category["alerts"] = {s: sum(s in i["status"] for i in items) for s in ("expired", "soon", "low")}
    return jsonify(
        categories=categories, templates=TEMPLATES, field_types=FIELD_TYPES, icons=CATEGORY_ICONS,
        currency=opts["currency"], ai=ai.is_configured(opts), ai_provider=opts["ai_provider"])


@app.post("/api/categories")
def api_category_create():
    values = clean_category(body())
    db = get_db()
    with db:
        new_id = insert_category(db, values)
    return jsonify(category=get_category(new_id)), 201


@app.put("/api/categories/<int:category_id>")
def api_category_update(category_id):
    """Save a category. Changes that would lose values need `confirm: true`."""
    old = get_category(category_id)
    payload = body()
    values = clean_category(payload)
    old_types = {x["key"]: x for x in old["fields"]}
    new_types = {x["key"]: x for x in values["fields"]}
    changed = [k for k in new_types if k in old_types and new_types[k]["type"] != old_types[k]["type"]]
    removed = [k for k in old_types if k not in new_types]
    db = get_db()
    losses, updates = {}, []
    if changed or removed:
        # Includes the trash, so restored items match the new fields too.
        for row in db.execute("SELECT id, data FROM items WHERE category_id=?", (category_id,)):
            data = json.loads(row["data"])
            before = dict(data)
            for key in removed:
                if data.pop(key, None) is not None:
                    losses[key] = losses.get(key, 0) + 1
            for key in changed:
                if key not in data:
                    continue
                try:
                    value = coerce(new_types[key]["type"], data[key])
                except ValueError:
                    value = None
                    losses[key] = losses.get(key, 0) + 1
                data.pop(key)
                if value is not None:
                    data[key] = value
            if data != before:
                updates.append((json.dumps(data, ensure_ascii=False), row["id"]))
    if losses and payload.get("confirm") is not True:
        raise ApiError("Dabei gehen gespeicherte Werte verloren", 409, losses=[
            {"label": old_types[k]["label"], "count": n, "removed": k in removed} for k, n in losses.items()])
    row = {**values, "fields": json.dumps(values["fields"], ensure_ascii=False)}
    with db:
        db.execute(f"UPDATE categories SET {', '.join(f'{c}=?' for c in row)} WHERE id=?",
                   [*row.values(), category_id])
        db.executemany("UPDATE items SET data=? WHERE id=?", updates)
    return jsonify(category=get_category(category_id))


@app.delete("/api/categories/<int:category_id>")
def api_category_delete(category_id):
    get_category(category_id)
    with get_db() as db:
        db.execute("UPDATE categories SET deleted=? WHERE id=?", (datetime.now().isoformat(), category_id))
    return jsonify(ok=True)


@app.post("/api/categories/<int:category_id>/restore")
def api_category_restore(category_id):
    with get_db() as db:
        db.execute("UPDATE categories SET deleted=NULL WHERE id=?", (category_id,))
    return jsonify(category=get_category(category_id))


@app.post("/api/categories/order")
def api_category_order():
    ids = body().get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        raise ApiError("Ungültige Reihenfolge")
    with get_db() as db:
        db.executemany("UPDATE categories SET position=? WHERE id=?", [(n, i) for n, i in enumerate(ids)])
    return jsonify(ok=True)


# ── Items ────────────────────────────────────────────────────────────────────

def clean_item(raw, category):
    values = raw.get("data")
    if not isinstance(values, dict):
        raise ApiError("Ungültige Daten")
    data = {}
    for field in category["fields"]:
        try:
            value = coerce(field["type"], values.get(field["key"]))
        except ValueError:
            raise ApiError(f"«{field['label']}»: Wert passt nicht zum Typ {FIELD_TYPES[field['type']]}",
                           field=field["key"])
        if value is not None:
            data[field["key"]] = value
    image = raw.get("image") or None
    if image is not None and not (isinstance(image, str) and IMAGE_NAME.fullmatch(image)):
        raise ApiError("Ungültiges Bild")
    return {
        "name": clean_text(raw.get("name"), category["name_label"], 300),
        "quantity": clean_int(raw.get("quantity"), "Menge", 0, 1_000_000),
        "image": image,
        "data": json.dumps(data, ensure_ascii=False),
    }


def get_item_row(item_id):
    row = get_db().execute("SELECT * FROM items WHERE id=? AND deleted IS NULL", (item_id,)).fetchone()
    if not row:
        raise ApiError("Eintrag nicht gefunden", 404)
    return row


def item_response(item_id, status=200):
    row = get_item_row(item_id)
    return jsonify(item=item_dict(row, get_category(row["category_id"]))), status


def log(db, item_id, category_id, name, action, quantity):
    db.execute(
        "INSERT INTO timeline (item_id, category_id, item_name, action, quantity, timestamp) VALUES (?,?,?,?,?,?)",
        (item_id, category_id, name, action, quantity, datetime.now().isoformat(timespec="seconds")))


def log_quantity(db, row, new_quantity, name):
    diff = new_quantity - row["quantity"]
    if diff:
        log(db, row["id"], row["category_id"], name, "restocked" if diff > 0 else "consumed", abs(diff))


@app.get("/api/categories/<int:category_id>/items")
def api_items(category_id):
    return jsonify(items=items_of(get_db(), get_category(category_id)))


@app.post("/api/categories/<int:category_id>/items")
def api_item_create(category_id):
    values = clean_item(body(), get_category(category_id))
    db = get_db()
    with db:
        row = {**values, "uid": uuid.uuid4().hex, "category_id": category_id,
               "added": datetime.now().isoformat(timespec="seconds")}
        new_id = db.execute(f"INSERT INTO items ({','.join(row)}) VALUES ({','.join('?' * len(row))})",
                            list(row.values())).lastrowid
        log(db, new_id, category_id, values["name"], "added", values["quantity"])
    return item_response(new_id, 201)


@app.get("/api/items/<int:item_id>")
def api_item(item_id):
    return item_response(item_id)


@app.put("/api/items/<int:item_id>")
def api_item_update(item_id):
    row = get_item_row(item_id)
    values = clean_item(body(), get_category(row["category_id"]))
    db = get_db()
    with db:
        db.execute("UPDATE items SET name=?, quantity=?, image=?, data=? WHERE id=?",
                   (values["name"], values["quantity"], values["image"], values["data"], item_id))
        log_quantity(db, row, values["quantity"], values["name"])
    return item_response(item_id)


@app.post("/api/items/<int:item_id>/quantity")
def api_item_quantity(item_id):
    delta = clean_int(body().get("delta"), "Änderung", -1_000_000, 1_000_000)
    db = get_db()
    row = get_item_row(item_id)
    quantity = min(max(row["quantity"] + delta, 0), 1_000_000)
    with db:
        db.execute("UPDATE items SET quantity=? WHERE id=?", (quantity, item_id))
        log_quantity(db, row, quantity, row["name"])
    return item_response(item_id)


@app.delete("/api/items/<int:item_id>")
def api_item_delete(item_id):
    row = get_item_row(item_id)
    with get_db() as db:
        db.execute("UPDATE items SET deleted=? WHERE id=?", (datetime.now().isoformat(), item_id))
        log(db, item_id, row["category_id"], row["name"], "removed", row["quantity"])
    return jsonify(ok=True)


@app.post("/api/items/<int:item_id>/restore")
def api_item_restore(item_id):
    with get_db() as db:
        if db.execute("UPDATE items SET deleted=NULL WHERE id=? AND deleted IS NOT NULL", (item_id,)).rowcount:
            db.execute("DELETE FROM timeline WHERE id = (SELECT MAX(id) FROM timeline "
                       "WHERE item_id=? AND action='removed')", (item_id,))
    return item_response(item_id)


@app.get("/api/search")
def api_search():
    """Search every category: name and all visible field values."""
    words = request.args.get("q", "").casefold().split()
    hits = []
    if words:
        db = get_db()
        for category in all_categories(db):
            keys = [x["key"] for x in category["fields"] if not x["hidden"]]
            for item in items_of(db, category):
                values = [item["data"].get(k) for k in keys]
                text = " ".join([item["name"], *(
                    " ".join(v) if isinstance(v, list) else str(v)
                    for v in values if v is not None and v is not True)]).casefold()
                if all(w in text for w in words):
                    hits.append(item)
    return jsonify(items=hits[:200], total=len(hits))


@app.get("/api/alerts")
def api_alerts():
    db = get_db()
    return jsonify(items=[i for c in all_categories(db) for i in items_of(db, c) if i["status"]])


# ── Photos ───────────────────────────────────────────────────────────────────

@app.post("/api/images")
def api_image_upload():
    """Store a photo, rotated upright and scaled down, as JPEG."""
    from PIL import Image, ImageOps
    upload = request.files.get("image")
    if not upload:
        raise ApiError("Kein Bild erhalten")
    try:
        with Image.open(upload.stream) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((MAX_IMAGE_PX, MAX_IMAGE_PX))
            if img.mode in ("RGBA", "LA", "P"):
                rgba = img.convert("RGBA")
                img = Image.new("RGB", rgba.size, "white")
                img.paste(rgba, mask=rgba.getchannel("A"))
            name = f"{uuid.uuid4().hex}.jpg"
            img.convert("RGB").save(os.path.join(upload_dir(), name), quality=85, optimize=True)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ApiError("Das Bild konnte nicht gelesen werden (JPG, PNG, WebP oder GIF)")
    return jsonify(image=name), 201


@app.get("/uploads/<name>")
def uploads(name):
    if not IMAGE_NAME.fullmatch(name):
        raise ApiError("Nicht gefunden", 404)
    return send_from_directory(os.path.abspath(upload_dir()), name, max_age=31536000)


@app.post("/api/categories/<int:category_id>/analyze")
def api_analyze(category_id):
    category, opts = get_category(category_id), load_options()
    if not ai.is_configured(opts):
        raise ApiError("Kein KI-Anbieter eingerichtet")
    name = body().get("image")
    path = os.path.join(upload_dir(), name) if isinstance(name, str) and IMAGE_NAME.fullmatch(name) else ""
    if not os.path.isfile(path):
        raise ApiError("Bild nicht gefunden", 404)
    with open(path, "rb") as fh:
        image_b64 = base64.standard_b64encode(fh.read()).decode()
    media_type = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[name.rsplit(".", 1)[1]]
    fields = [x for x in category["fields"] if not x["hidden"]]
    try:
        item_name, data = ai.analyze(opts, category, fields, image_b64, media_type)
    except Exception as e:  # every provider SDK raises its own error types
        app.logger.warning("AI analysis failed: %s: %s", type(e).__name__, e)
        raise ApiError(f"Die KI-Erkennung ist fehlgeschlagen ({type(e).__name__}). "
                       "Details stehen im Add-on-Protokoll.", 502)
    return jsonify(name=item_name, data=data)


# ── Timeline, statistics, Home Assistant ─────────────────────────────────────

@app.get("/api/timeline")
def api_timeline():
    category_id = request.args.get("category", type=int)
    before = request.args.get("before", type=int)
    sql = ("SELECT t.*, i.image, (i.id IS NOT NULL AND i.deleted IS NULL) AS available FROM timeline t "
           "JOIN categories c ON c.id = t.category_id AND c.deleted IS NULL "
           "LEFT JOIN items i ON i.id = t.item_id WHERE 1=1")
    params = []
    if category_id:
        sql, params = sql + " AND t.category_id=?", [*params, category_id]
    if before:
        sql, params = sql + " AND t.id<?", [*params, before]
    rows = [dict(r) for r in get_db().execute(sql + " ORDER BY t.id DESC LIMIT 51", params)]
    return jsonify(entries=rows[:50], more=len(rows) > 50)


@app.get("/api/categories/<int:category_id>/stats")
def api_stats(category_id):
    """Figures derived from the field types, so they work for any category."""
    db, category = get_db(), get_category(category_id)
    items = items_of(db, category)
    stock = [i for i in items if i["quantity"] > 0]
    sums, groups, averages = [], [], []
    for field in category["fields"]:
        if field["hidden"]:
            continue
        have = [(i["data"][field["key"]], i["quantity"]) for i in stock if field["key"] in i["data"]]
        if not have:
            continue
        if field["type"] == "price":
            sums.append({"label": field["label"], "total": round(sum(v * q for v, q in have), 2),
                         "known": len(have)})
        elif field["type"] == "rating":
            averages.append({"label": field["label"], "value": round(sum(v for v, _ in have) / len(have), 1),
                             "known": len(have)})
        elif field["type"] in ("select", "tags", "bool", "rating") or field["filter"]:
            counts = {}
            for value, quantity in have:
                for part in value if isinstance(value, list) else [value]:
                    label = "Ja" if part is True else str(part)
                    counts[label] = counts.get(label, 0) + quantity
            if field["type"] == "bool":
                rest = sum(i["quantity"] for i in stock) - counts.get("Ja", 0)
                if rest:
                    counts["Nein"] = rest
            top = sorted(counts.items(), key=lambda x: (-x[1], x[0]))
            groups.append({"label": field["label"], "values": top[:10], "more": max(len(top) - 10, 0)})
    today = date.today()  # the current month and the 11 before it
    since = date(today.year, 1, 1) if today.month == 12 else date(today.year - 1, today.month + 1, 1)
    months = {}
    for row in db.execute(
            "SELECT substr(timestamp, 1, 7) AS month, action, SUM(quantity) AS n FROM timeline "
            "WHERE category_id=? AND timestamp>=? GROUP BY month, action", (category_id, since.isoformat())):
        entry = months.setdefault(row["month"], {"in": 0, "out": 0})
        entry["in" if row["action"] in ("added", "restocked") else "out"] += row["n"]
    series, year, month = [], since.year, since.month
    for _ in range(12):
        key = f"{year}-{month:02d}"
        series.append({"month": key, **months.get(key, {"in": 0, "out": 0})})
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return jsonify(
        items=len(stock), empty=len(items) - len(stock), quantity=sum(i["quantity"] for i in stock),
        alerts={s: sum(s in i["status"] for i in items) for s in ("expired", "soon", "low")},
        sums=sums, averages=averages, groups=groups, months=series)


@app.get("/api/summary")
def api_summary():
    """For Home Assistant REST sensors."""
    db, result = get_db(), []
    for category in all_categories(db):
        items = items_of(db, category)
        entry = {"id": category["id"], "name": category["name"], "items": len(items),
                 "quantity": sum(i["quantity"] for i in items)}
        for status in ("expired", "soon", "low"):
            entry[status] = [i["name"] for i in items if status in i["status"]]
        result.append(entry)
    return jsonify(
        total_quantity=sum(c["quantity"] for c in result),
        **{s: sum(len(c[s]) for c in result) for s in ("expired", "soon", "low")},
        categories=result)


# ── Backup ───────────────────────────────────────────────────────────────────

CATEGORY_KEYS = ("uid", "name", "icon", "color", "unit_one", "unit_many", "name_label", "warn_days", "fields")


def csv_cell(value):
    if value is True:
        return "Ja"
    if isinstance(value, list):
        value = ", ".join(value)
    # A leading = + - @ would run as a formula in Excel.
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return "" if value is None else value


@app.get("/api/export")
def api_export():
    db, backup, images = get_db(), [], set()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for number, category in enumerate(all_categories(db), 1):
            rows = db.execute("SELECT * FROM items WHERE category_id=? AND deleted IS NULL ORDER BY id",
                              (category["id"],)).fetchall()
            items = [{"uid": r["uid"], "name": r["name"], "quantity": r["quantity"], "image": r["image"],
                      "added": r["added"], "data": json.loads(r["data"])} for r in rows]
            images |= {i["image"] for i in items if i["image"]}
            backup.append({**{k: category[k] for k in CATEGORY_KEYS}, "items": items})
            table = io.StringIO()
            writer = csv.writer(table, delimiter=";")
            writer.writerow([category["name_label"], "Menge", *(x["label"] for x in category["fields"])])
            for item in items:
                writer.writerow([csv_cell(item["name"]), item["quantity"],
                                 *(csv_cell(item["data"].get(x["key"])) for x in category["fields"])])
            safe = re.sub(r"[^\w\- ]", "_", category["name"]).strip()
            archive.writestr(f"tabellen/{number:02d} {safe}.csv", "\ufeff" + table.getvalue())
        archive.writestr("backup.json", json.dumps(
            {"format": "collection-tracker", "version": 1, "categories": backup}, ensure_ascii=False, indent=1))
        for name in sorted(images):
            path = os.path.join(upload_dir(), name)
            if os.path.isfile(path):
                archive.write(path, f"images/{name}", zipfile.ZIP_STORED)
    return Response(buffer.getvalue(), mimetype="application/zip", headers={
        "Content-Disposition": f"attachment; filename=sammlungen-{date.today().isoformat()}.zip"})


@app.post("/api/import")
def api_import():
    """Add everything from a backup that is not here yet. Never overwrites."""
    upload = request.files.get("file")
    if not upload:
        raise ApiError("Keine Datei erhalten")
    added = {"categories": 0, "items": 0, "skipped": 0}
    db = get_db()
    try:
        with zipfile.ZipFile(upload.stream) as archive:
            backup = json.loads(archive.read("backup.json"))
            if backup.get("format") != "collection-tracker" or backup.get("version") != 1:
                raise ApiError("Das ist keine Sicherung des Collection Trackers")
            wanted = set()
            with db:
                for raw in backup["categories"]:
                    values, uid = clean_category(raw), clean_text(raw["uid"], "Kennung", 64)
                    db.execute("DELETE FROM categories WHERE uid=? AND deleted IS NOT NULL", (uid,))
                    row = db.execute("SELECT * FROM categories WHERE uid=?", (uid,)).fetchone()
                    if row:
                        category = category_dict(row)
                    else:
                        category = {**values, "id": insert_category(db, values, uid)}
                        added["categories"] += 1
                    for raw_item in raw["items"]:
                        item = clean_item(raw_item, category)
                        item_uid = clean_text(raw_item["uid"], "Kennung", 64)
                        db.execute("DELETE FROM items WHERE uid=? AND deleted IS NOT NULL", (item_uid,))
                        if db.execute("SELECT 1 FROM items WHERE uid=?", (item_uid,)).fetchone():
                            added["skipped"] += 1
                            continue
                        added_on = datetime.fromisoformat(raw_item["added"]).isoformat(timespec="seconds")
                        new_id = db.execute(
                            "INSERT INTO items (uid, category_id, name, quantity, image, data, added) "
                            "VALUES (?,?,?,?,?,?,?)",
                            (item_uid, category["id"], item["name"], item["quantity"], item["image"],
                             item["data"], added_on)).lastrowid
                        log(db, new_id, category["id"], item["name"], "added", item["quantity"])
                        added["items"] += 1
                        if item["image"]:
                            wanted.add(item["image"])
                members = set(archive.namelist())
                for name in wanted:
                    target = os.path.join(upload_dir(), name)
                    if f"images/{name}" in members and not os.path.exists(target):
                        content = archive.read(f"images/{name}")
                        with open(target, "wb") as fh:
                            fh.write(content)
    except (zipfile.BadZipFile, KeyError, TypeError, AttributeError, ValueError) as e:
        app.logger.warning("Import failed: %s: %s", type(e).__name__, e)
        raise ApiError("Die Datei ist keine gültige Sicherung. Es wurde nichts importiert.")
    return jsonify(added)


if __name__ == "__main__":
    from waitress import serve
    init_db()
    cleanup()
    serve(app, host="0.0.0.0", port=int(os.environ.get("PORT", 5050)), threads=8,
          max_request_body_size=app.config["MAX_CONTENT_LENGTH"])
