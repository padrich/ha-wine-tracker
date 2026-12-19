"""Tests for the multi-photo label queue (label_queue.py and /api/label-jobs)."""
import io
import json
import os
from unittest.mock import MagicMock, patch

import pytest

import app as wine_app
import label_queue
from label_queue import validate_label_fields

AI_OPTS = {"ai_provider": "ollama", "ollama_host": "http://ollama:11434", "ollama_model": "gemma3:4b"}
XHR = {"X-Requested-With": "XMLHttpRequest"}


def _png():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buf, format="PNG")
    buf.seek(0)
    return buf


@pytest.fixture
def ai_on(monkeypatch):
    monkeypatch.setattr(wine_app, "load_options", lambda: {**wine_app.HA_OPTIONS, **AI_OPTS})
    monkeypatch.setattr(wine_app.LABEL_WORKER, "wake", lambda: None)


def _upload(client, n=1):
    data = {"images": [(_png(), f"label{i}.png") for i in range(n)]}
    return client.post("/api/label-jobs", data=data, content_type="multipart/form-data", headers=XHR)


def _run_worker(analyze):
    return label_queue.process_next_job(wine_app.DB_PATH, analyze, wine_app.WINE_TYPES,
                                        sleep=lambda s: None)


def _job(db, job_id):
    row = db.execute("SELECT * FROM label_jobs WHERE id=?", (job_id,)).fetchone()
    return label_queue.job_to_dict(row) if row else None


GOOD = {"name": "Château Test", "vintage": 2019, "wine_type": "Rotwein",
        "alcohol_pct": 13.5, "region": "Bordeaux", "producer": "Domaine X",
        "food_pairings": ["Lamm"], "bottle_format": 0.75}


# ── validate_label_fields ────────────────────────────────────────────────────

class TestValidate:
    def test_valid(self):
        fields, issues = validate_label_fields(GOOD, wine_app.WINE_TYPES, current_year=2026)
        assert issues == []
        assert fields["vintage"] == 2019 and fields["wine_type"] == "Rotwein"

    def test_missing_name_and_type(self):
        fields, issues = validate_label_fields({"vintage": 2019}, wine_app.WINE_TYPES, 2026)
        codes = {i["code"] for i in issues}
        assert codes == {"name_missing", "type_missing"}

    @pytest.mark.parametrize("year", [1899, 2027, "NV", 2019.5, True])
    def test_invalid_year(self, year):
        fields, issues = validate_label_fields({**GOOD, "vintage": year}, wine_app.WINE_TYPES, 2026)
        assert [i["code"] for i in issues] == ["year_invalid"]
        assert issues[0]["value"] == year
        assert fields["vintage"] is None

    @pytest.mark.parametrize("year,expected", [(None, None), ("", None), ("2020", 2020), (1900, 1900), (2026, 2026)])
    def test_valid_years(self, year, expected):
        fields, issues = validate_label_fields({**GOOD, "vintage": year}, wine_app.WINE_TYPES, 2026)
        assert issues == [] and fields["vintage"] == expected

    def test_type_case_normalized(self):
        fields, issues = validate_label_fields({**GOOD, "wine_type": "weisswein"}, wine_app.WINE_TYPES, 2026)
        assert issues == [] and fields["wine_type"] == "Weisswein"

    def test_type_unknown(self):
        fields, issues = validate_label_fields({**GOOD, "wine_type": "Orange Wine"}, wine_app.WINE_TYPES, 2026)
        assert issues == [{"field": "type", "code": "type_invalid", "value": "Orange Wine"}]
        assert fields["wine_type"] == ""

    @pytest.mark.parametrize("alc,expected", [(None, None), ("13,5 %", 13.5), (0, 0.0), (25, 25.0)])
    def test_valid_alcohol(self, alc, expected):
        fields, issues = validate_label_fields({**GOOD, "alcohol_pct": alc}, wine_app.WINE_TYPES, 2026)
        assert issues == [] and fields["alcohol_pct"] == expected

    @pytest.mark.parametrize("alc", [-1, 25.1, 135, "stark"])
    def test_invalid_alcohol(self, alc):
        fields, issues = validate_label_fields({**GOOD, "alcohol_pct": alc}, wine_app.WINE_TYPES, 2026)
        assert [i["code"] for i in issues] == ["alcohol_invalid"]
        assert fields["alcohol_pct"] is None

    def test_not_a_dict(self):
        _, issues = validate_label_fields(["x"], wine_app.WINE_TYPES, 2026)
        assert {"name_missing", "type_missing"} <= {i["code"] for i in issues}


# ── Upload / list ────────────────────────────────────────────────────────────

class TestUpload:
    def test_requires_ai(self, client):
        resp = _upload(client)
        assert resp.status_code == 400 and resp.get_json()["error"] == "no_api_key"

    def test_multiple_photos_become_queued_jobs(self, client, ai_on, upload_dir):
        resp = _upload(client, 3)
        data = resp.get_json()
        assert resp.status_code == 200 and len(data["created"]) == 3
        assert [j["status"] for j in data["jobs"]] == ["queued"] * 3
        for j in data["jobs"]:
            assert os.path.isfile(os.path.join(upload_dir, j["image"]))
        assert len(client.get("/api/label-jobs").get_json()["jobs"]) == 3

    def test_no_image(self, client, ai_on):
        resp = client.post("/api/label-jobs", data={}, content_type="multipart/form-data")
        assert resp.status_code == 400


# ── Worker ───────────────────────────────────────────────────────────────────

class TestWorker:
    def test_empty_queue(self, app):
        assert _run_worker(lambda img: GOOD) is False

    def test_jobs_run_in_order_one_at_a_time(self, client, ai_on, db):
        ids = _upload(client, 2).get_json()["created"]
        seen = []

        def analyze(img):
            seen.append(img)
            # the other job is still waiting while this one runs
            statuses = [r[0] for r in db.execute("SELECT status FROM label_jobs ORDER BY id")]
            assert statuses.count("running") == 1
            return GOOD

        assert _run_worker(analyze) and _run_worker(analyze)
        assert len(seen) == 2
        assert [_job(db, i)["status"] for i in ids] == ["checked", "checked"]

    def test_warnings(self, client, ai_on, db):
        job_id = _upload(client).get_json()["created"][0]
        _run_worker(lambda img: {"name": "", "vintage": 1850, "wine_type": "Rotwein"})
        job = _job(db, job_id)
        assert job["status"] == "checked_warnings"
        assert {i["code"] for i in job["issues"]} == {"name_missing", "year_invalid"}

    def test_retries_then_success(self, client, ai_on, db):
        job_id = _upload(client).get_json()["created"][0]
        calls = MagicMock(side_effect=[TimeoutError("timeout"), GOOD])
        _run_worker(calls)
        job = _job(db, job_id)
        assert calls.call_count == 2 and job["attempts"] == 2 and job["status"] == "checked"
        assert job["error"] is None

    def test_fails_after_two_retries(self, client, ai_on, db):
        job_id = _upload(client).get_json()["created"][0]
        calls = MagicMock(side_effect=RuntimeError("Ollama down"))
        _run_worker(calls)
        job = _job(db, job_id)
        assert calls.call_count == 3  # 1 try + 2 retries
        assert job["status"] == "failed" and job["error"] == "Ollama down"

    def test_restart_requeues_running_job(self, client, ai_on, db):
        job_id = _upload(client).get_json()["created"][0]
        db.execute("UPDATE label_jobs SET status='running', attempts=1 WHERE id=?", (job_id,))
        db.commit()
        label_queue.reset_interrupted_jobs(db)
        assert _job(db, job_id)["status"] == "queued"
        _run_worker(lambda img: GOOD)
        assert _job(db, job_id)["attempts"] == 2

    def test_queue_uses_long_ollama_timeout(self, client, ai_on, db):
        _upload(client)
        resp = MagicMock()
        resp.json.return_value = {"message": {"content": json.dumps(GOOD)}}
        with patch("requests.post", return_value=resp) as post:
            _run_worker(wine_app._label_job_analyze)
        assert post.call_args.kwargs["timeout"] >= 900

    def test_single_analyze_keeps_short_timeout(self):
        resp = MagicMock()
        resp.json.return_value = {"message": {"content": "{}"}}
        with patch("requests.post", return_value=resp) as post:
            wine_app._call_ai_ollama([{"role": "user", "content": "x"}], None, AI_OPTS, None, None)
        assert post.call_args.kwargs["timeout"] == 120


# ── Accept / edit / discard / retry ──────────────────────────────────────────

class TestActions:
    def _checked_job(self, client, db, fields=GOOD):
        job_id = _upload(client).get_json()["created"][0]
        _run_worker(lambda img: fields)
        return _job(db, job_id)

    def test_nothing_saved_before_accept(self, client, ai_on, db):
        self._checked_job(client, db)
        assert db.execute("SELECT COUNT(*) FROM wines").fetchone()[0] == 0

    def test_accept_saves_wine_with_photo(self, client, ai_on, db):
        job = self._checked_job(client, db)
        resp = client.post(f"/api/label-jobs/{job['id']}/accept", headers=XHR)
        data = resp.get_json()
        assert resp.status_code == 200 and data["ok"]
        wine = db.execute("SELECT * FROM wines").fetchone()
        assert wine["name"] == "Château Test" and wine["year"] == 2019
        assert wine["image"] == job["image"] and wine["alcohol_pct"] == 13.5
        assert json.loads(wine["food_pairings"]) == ["Lamm"]
        assert _job(db, job["id"]) is None
        assert db.execute("SELECT action FROM timeline WHERE wine_id=?", (wine["id"],)).fetchone()[0] == "added"

    def test_accept_refused_with_warnings(self, client, ai_on, db):
        job = self._checked_job(client, db, {**GOOD, "name": ""})
        resp = client.post(f"/api/label-jobs/{job['id']}/accept", headers=XHR)
        assert resp.status_code == 409
        assert db.execute("SELECT COUNT(*) FROM wines").fetchone()[0] == 0

    def test_accept_refused_while_queued(self, client, ai_on, db):
        job_id = _upload(client).get_json()["created"][0]
        assert client.post(f"/api/label-jobs/{job_id}/accept", headers=XHR).status_code == 409

    def test_edit_form_save_closes_job(self, client, ai_on, db):
        job = self._checked_job(client, db, {**GOOD, "name": ""})
        resp = client.post("/add", data={"name": "Korrigiert", "ai_image": job["image"],
                                         "label_job_id": str(job["id"])}, headers=XHR)
        assert resp.get_json()["ok"]
        assert db.execute("SELECT image FROM wines").fetchone()[0] == job["image"]
        assert _job(db, job["id"]) is None

    def test_discard_removes_job_and_photo(self, client, ai_on, db, upload_dir):
        job = self._checked_job(client, db)
        resp = client.delete(f"/api/label-jobs/{job['id']}", headers=XHR)
        assert resp.status_code == 200 and _job(db, job["id"]) is None
        assert not os.path.exists(os.path.join(upload_dir, job["image"]))

    def test_retry_failed_job(self, client, ai_on, db):
        job_id = _upload(client).get_json()["created"][0]
        _run_worker(MagicMock(side_effect=RuntimeError("x")))
        assert client.post(f"/api/label-jobs/{job_id}/retry", headers=XHR).status_code == 200
        job = _job(db, job_id)
        assert job["status"] == "queued" and job["attempts"] == 0

    def test_retry_only_failed(self, client, ai_on, db):
        job_id = _upload(client).get_json()["created"][0]
        assert client.post(f"/api/label-jobs/{job_id}/retry", headers=XHR).status_code == 404

    def test_cleanup_keeps_queued_photos(self, client, ai_on, db, upload_dir):
        job_id = _upload(client).get_json()["created"][0]
        path = os.path.join(upload_dir, _job(db, job_id)["image"])
        os.utime(path, (0, 0))  # pretend it is old
        wine_app.cleanup_orphan_uploads()
        assert os.path.exists(path)

    def test_readonly_cannot_upload(self, auth_client, ai_on):
        c = auth_client({"viewer": ("pw", "readonly")})
        c.post("/login", data={"username": "viewer", "password": "pw"})
        resp = c.post("/api/label-jobs", data={"images": [(_png(), "a.png")]},
                      content_type="multipart/form-data", headers=XHR)
        assert resp.status_code == 403
