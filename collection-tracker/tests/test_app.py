import io
import json
import os
import re
import sys
from datetime import date, timedelta

import pytest

APP_DIR = os.path.join(os.path.dirname(__file__), "..", "app")
sys.path.insert(0, APP_DIR)
import ai  # noqa: E402
import app as ct  # noqa: E402
import catalog  # noqa: E402


class Api:
    def __init__(self, client):
        self.client = client

    def __call__(self, method, path, payload=None, status=200, **kw):
        if payload is not None:
            kw["json"] = payload
        res = self.client.open(path, method=method, headers={"X-Requested-With": "fetch"}, **kw)
        assert res.status_code == status, res.get_data(as_text=True)
        return res.get_json()


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(ct, "OPTIONS_PATH", str(tmp_path / "options.json"))
    ct.init_db()
    return Api(ct.app.test_client())


def tpl(id):
    return next(t for t in catalog.TEMPLATES if t["id"] == id)


def make(api, template="freezer", **changes):
    return api("POST", "/api/categories", {**tpl(template), **changes}, 201)["category"]


def add(api, cat, name="Erbsen", quantity=1, image=None, **data):
    return api("POST", f"/api/categories/{cat['id']}/items",
               {"name": name, "quantity": quantity, "image": image, "data": data}, 201)["item"]


def days(n):
    return (date.today() + timedelta(days=n)).isoformat()


@pytest.mark.parametrize("t", catalog.TEMPLATES, ids=lambda t: t["id"])
def test_every_template_can_be_created(api, t):
    assert make(api, t["id"])["fields"] == t["fields"]


def test_icons_exist_in_stylesheet():
    with open(os.path.join(APP_DIR, "static", "lucide.css"), encoding="utf-8") as fh:
        have = set(re.findall(r"\.lucide-([\w-]+) \{", fh.read()))
    assert set(catalog.CATEGORY_ICONS) <= have
    assert {t["icon"] for t in catalog.TEMPLATES} <= set(catalog.CATEGORY_ICONS)


@pytest.mark.parametrize("type_,raw,want", [
    ("number", "1'200,5", 1200.5), ("number", "3", 3), ("price", "0", 0), ("tags", "a, b,,a", ["a", "b"]),
    ("bool", False, None), ("bool", "Ja", True), ("rating", 0, None), ("year", "2020-05-01", 2020),
    ("url", "example.com/x", "https://example.com/x"), ("text", ["a", "b"], "a, b"), ("text", " ", None),
])
def test_coerce(type_, raw, want):
    assert catalog.coerce(type_, raw) == want


@pytest.mark.parametrize("type_,raw", [
    ("number", "abc"), ("number", "1e999"), ("number", "nan"), ("number", "1.200,50"), ("rating", 6), ("date", "2025-02-30"),
    ("url", "javascript://alert(1)"), ("bool", "vielleicht"), ("year", 1.5), ("text", {"a": 1}),
])
def test_coerce_rejects(type_, raw):
    with pytest.raises(ValueError):
        catalog.coerce(type_, raw)


def test_status_flags(api):
    cat = make(api, "pantry")
    assert add(api, cat, best_before=days(-1))["status"] == ["expired"]
    assert add(api, cat, best_before=days(30))["status"] == ["soon"]
    assert add(api, cat, best_before=days(31))["status"] == []
    assert add(api, cat, min_stock=2)["status"] == ["low"]
    assert add(api, cat, quantity=0, best_before=days(-1), min_stock=1)["status"] == ["low"]
    alerts = api("GET", "/api/state")["categories"][0]["alerts"]
    assert alerts == {"expired": 1, "soon": 1, "low": 2}
    summary = api("GET", "/api/summary")
    assert (summary["expired"], summary["soon"], summary["low"]) == (1, 1, 2)


def test_custom_category_and_field_changes(api):
    cat = make(api, fields=[{"label": "Farbe", "type": "text"}, {"label": "Höhe", "type": "text"}])
    color, height = (f["key"] for f in cat["fields"])
    a = add(api, cat, "A", **{color: "rot", height: "12"})
    b = add(api, cat, "B", **{height: "hoch"})
    url = f"/api/categories/{cat['id']}"

    # Rename, reorder, hide and add: nothing is lost, no confirmation.
    cat["fields"][0].update(label="Farbton", hidden=True)
    cat["fields"] = [*reversed(cat["fields"]), {"label": "Neu", "type": "bool"}]
    cat = api("PUT", url, cat)["category"]
    assert [f["label"] for f in cat["fields"]] == ["Höhe", "Farbton", "Neu"]
    assert api("GET", f"/api/items/{a['id']}")["item"]["data"] == {color: "rot", height: "12"}

    # Type change with one value that does not fit, plus a removed field.
    cat["fields"] = [{**cat["fields"][0], "type": "number"}]
    res = api("PUT", url, cat, 409)
    assert {(x["label"], x["count"], x["removed"]) for x in res["losses"]} == {
        ("Höhe", 1, False), ("Farbton", 1, True)}
    assert api("GET", f"/api/items/{b['id']}")["item"]["data"] == {height: "hoch"}
    api("PUT", url, {**cat, "confirm": True})
    assert api("GET", f"/api/items/{a['id']}")["item"]["data"] == {height: 12}
    assert api("GET", f"/api/items/{b['id']}")["item"]["data"] == {}


@pytest.mark.parametrize("change", [
    {"name": " "}, {"icon": "nope"}, {"color": "red"}, {"warn_days": -1}, {"warn_days": None},
    {"fields": [{"label": "", "type": "text"}]}, {"fields": [{"label": "X", "type": "magic"}]},
    {"fields": [{"label": "X", "type": "select"}]},
    {"fields": [{"key": "a", "label": "X", "type": "text"}, {"key": "a", "label": "Y", "type": "text"}]},
])
def test_invalid_category(api, change):
    api("POST", "/api/categories", {**tpl("cds"), **change}, 400)


def test_item_lifecycle_and_timeline(api):
    cat = make(api)
    item = add(api, cat, quantity=3)
    path = f"/api/items/{item['id']}"
    assert api("POST", path + "/quantity", {"delta": -1})["item"]["quantity"] == 2
    assert api("POST", path + "/quantity", {"delta": -9})["item"]["quantity"] == 0
    api("PUT", path, {"name": "Bohnen", "quantity": 5, "data": {"weight": "450"}})
    api("DELETE", path)
    api("GET", path, status=404)
    entries = api("GET", "/api/timeline")["entries"]
    assert [(e["action"], e["quantity"]) for e in entries] == [
        ("removed", 5), ("restocked", 5), ("consumed", 2), ("consumed", 1), ("added", 3)]
    assert api("POST", path + "/restore", {})["item"]["data"] == {"weight": 450}
    assert len(api("GET", "/api/timeline")["entries"]) == 4


def test_invalid_item_names_the_field(api):
    cat = make(api)
    res = api("POST", f"/api/categories/{cat['id']}/items", {"name": "x", "quantity": 1, "data": {"weight": "viel"}}, 400)
    assert res["field"] == "weight"
    for bad in ({"name": ""}, {"quantity": -1}, {"quantity": 1.5}, {"image": "../../etc/passwd"}):
        api("POST", f"/api/categories/{cat['id']}/items", {"name": "x", "quantity": 1, "data": {}, **bad}, 400)


def test_category_delete_restore_and_order(api):
    a, b = make(api), make(api, "cds")
    add(api, a)
    api("DELETE", f"/api/categories/{a['id']}")
    assert [c["id"] for c in api("GET", "/api/state")["categories"]] == [b["id"]]
    assert api("GET", "/api/search?q=erbsen")["total"] == 0
    api("POST", f"/api/categories/{a['id']}/restore", {})
    api("POST", "/api/categories/order", {"ids": [b["id"], a["id"]]})
    assert [c["id"] for c in api("GET", "/api/state")["categories"]] == [b["id"], a["id"]]


def test_search_spans_categories(api):
    add(api, make(api), "Erbsen", location="Schublade 2")
    add(api, make(api, "cds"), "Thriller", artist="Michael Jackson", genre=["Pop"])
    assert [i["name"] for i in api("GET", "/api/search?q=pop JACKSON")["items"]] == ["Thriller"]
    assert [i["name"] for i in api("GET", "/api/search?q=schublade")["items"]] == ["Erbsen"]


def test_stats(api):
    cat = make(api, "lego")
    add(api, cat, "A", quantity=2, price=100, value="150", theme="City", rating=4, complete=True)
    add(api, cat, "B", quantity=1, price=50, theme="Technic")
    add(api, cat, "C", quantity=0, price=999)
    s = api("GET", f"/api/categories/{cat['id']}/stats")
    assert (s["items"], s["empty"], s["quantity"]) == (2, 1, 3)
    assert {x["label"]: x["total"] for x in s["sums"]} == {"Kaufpreis": 250, "Aktueller Wert": 300}
    groups = {x["label"]: x["values"] for x in s["groups"]}
    assert groups["Themenwelt"] == [["City", 2], ["Technic", 1]]
    assert groups["Vollständig"] == [["Ja", 2], ["Nein", 1]]
    assert len(s["months"]) == 12 and s["months"][-1] == {"month": date.today().isoformat()[:7], "in": 3, "out": 0}


def photo(api, mode="RGBA", size=(3000, 1000), fmt="PNG"):
    from PIL import Image
    buf = io.BytesIO()
    Image.new(mode, size).save(buf, fmt)
    buf.seek(0)
    return api("POST", "/api/images", data={"image": (buf, "x.png")}, status=201)["image"]


def test_photo_upload(api):
    from PIL import Image
    name = photo(api)
    with Image.open(os.path.join(ct.upload_dir(), name)) as img:
        assert (img.format, img.size) == ("JPEG", (1800, 600))
    assert api.client.get("/uploads/" + name).status_code == 200
    assert api.client.get("/uploads/..%2fcollection.db").status_code == 404
    api("POST", "/api/images", data={"image": (io.BytesIO(b"<svg/>"), "x.png")}, status=400)


def test_backup_roundtrip(api, tmp_path, monkeypatch):
    cat = make(api, "movies")
    name = photo(api)
    add(api, cat, "=Alien", image=name, genre=["Horror"], seen=True, price="9.90")
    add(api, cat, "Heat")
    before = api("GET", f"/api/categories/{cat['id']}/items")["items"]
    dump = api.client.get("/api/export").data
    send = lambda content, status=200: api("POST", "/api/import", data={"file": (io.BytesIO(content), "b.zip")}, status=status)

    assert send(dump) == {"categories": 0, "items": 0, "skipped": 2}
    api("DELETE", f"/api/items/{before[0]['id']}")
    assert send(dump) == {"categories": 0, "items": 1, "skipped": 1}

    monkeypatch.setattr(ct, "DATA_DIR", str(tmp_path / "other"))
    ct.init_db()
    assert send(dump) == {"categories": 1, "items": 2, "skipped": 0}
    after = api("GET", "/api/categories/1/items")["items"]
    strip = lambda items: [{k: v for k, v in i.items() if k != "id"} for i in items]
    assert strip(after) == strip(before)
    assert os.path.isfile(os.path.join(ct.upload_dir(), name))
    send(b"garbage", 400)

    import zipfile
    with zipfile.ZipFile(io.BytesIO(dump)) as z:
        table = z.read("tabellen/01 DVDs & Blu-rays.csv" if "tabellen/01 DVDs & Blu-rays.csv" in z.namelist()
                       else "tabellen/01 DVDs _ Blu-rays.csv").decode("utf-8-sig")
    assert "'=Alien" in table


def test_failed_import_changes_nothing(api):
    import zipfile
    good = {**{k: v for k, v in tpl("cds").items()}, "uid": "u1", "items": []}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("backup.json", json.dumps({"format": "collection-tracker", "version": 1,
                                              "categories": [good, {**good, "uid": "u2", "color": "x"}]}))
    api("POST", "/api/import", data={"file": (io.BytesIO(buf.getvalue()), "b.zip")}, status=400)
    assert api("GET", "/api/state")["categories"] == []


def test_cleanup_keeps_used_and_fresh_photos(api):
    cat = make(api)
    used, fresh, orphan = photo(api), photo(api), photo(api)
    add(api, cat, image=used)
    for name in (used, orphan):
        os.utime(os.path.join(ct.upload_dir(), name), (0, 0))
    ct.cleanup()
    assert set(os.listdir(ct.upload_dir())) == {used, fresh}


def test_cross_site_writes_are_blocked(api):
    assert api.client.post("/api/categories", json=tpl("cds")).status_code == 403


def test_ai_answer_is_checked(api, monkeypatch, tmp_path):
    cat = make(api, "lego")
    name = photo(api)
    path = f"/api/categories/{cat['id']}/analyze"
    api("POST", path, {"image": name}, 400)
    (tmp_path / "options.json").write_text('{"ai_provider": "anthropic", "anthropic_api_key": "k"}')
    assert api("GET", "/api/state")["ai"] is True
    seen = {}

    def fake(provider, messages, *args, **kw):
        seen.update(prompt=messages[0]["content"], media=kw["media_type"])
        return 'Gern!\n```json\n{"name": " Falke ", "data": {"pieces": "7541", "theme": "Erfunden", ' \
               '"year": "bald", "box": true, "unknown": 1}}\n```'
    monkeypatch.setattr(ai, "_call_ai", fake)
    assert api("POST", path, {"image": name}) == {"name": "Falke", "data": {"pieces": 7541, "box": True}}
    assert "Set-Nummer" in seen["prompt"] and seen["media"] == "image/jpeg"
    monkeypatch.setattr(ai, "_call_ai", lambda *a, **k: "keine Ahnung")
    api("POST", path, {"image": name}, 502)
