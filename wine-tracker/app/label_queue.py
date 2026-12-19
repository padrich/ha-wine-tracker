# ── Wine Tracker - Label photo queue ──────────────────────────────────────────
# Several label photos can be uploaded at once. Each photo becomes a job in the
# label_jobs table; one background worker analyzes them one after another, so
# a CPU-only AI server (e.g. Ollama) never gets parallel requests. Results are
# checked automatically and only become wines after the user accepts them.
#
# Status flow:
#   queued -> running -> done -> checked | checked_warnings
#                     \-> (retry, at most MAX_ATTEMPTS tries) -> failed
# Accepting or discarding a job deletes its row.

import json
import logging
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date, datetime

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_CHECKED = "checked"
STATUS_CHECKED_WARNINGS = "checked_warnings"
STATUS_FAILED = "failed"
STATUSES = (STATUS_QUEUED, STATUS_RUNNING, STATUS_DONE,
            STATUS_CHECKED, STATUS_CHECKED_WARNINGS, STATUS_FAILED)

MAX_ATTEMPTS = 3            # first try + 2 retries
QUEUE_AI_TIMEOUT = 900      # seconds; CPU-only models need minutes per photo
RETRY_DELAY = 10            # seconds between tries of the same job
MIN_VINTAGE = 1900
MAX_ALCOHOL = 25

log = logging.getLogger(__name__)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def create_table(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS label_jobs (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            image     TEXT NOT NULL,
            status    TEXT NOT NULL,
            attempts  INTEGER NOT NULL DEFAULT 0,
            fields    TEXT,
            issues    TEXT,
            error     TEXT,
            created   TEXT NOT NULL,
            updated   TEXT NOT NULL
        )
    """)


def reset_interrupted_jobs(db):
    """Put jobs that were running when the app stopped back into the queue."""
    db.execute("UPDATE label_jobs SET status=?, updated=? WHERE status=?",
               (STATUS_QUEUED, _now(), STATUS_RUNNING))
    db.commit()


def add_job(db, image):
    now = _now()
    cur = db.execute(
        "INSERT INTO label_jobs (image, status, attempts, created, updated) VALUES (?,?,0,?,?)",
        (image, STATUS_QUEUED, now, now),
    )
    return cur.lastrowid


def job_to_dict(row):
    job = dict(row)
    job["fields"] = json.loads(job["fields"]) if job.get("fields") else None
    job["issues"] = json.loads(job["issues"]) if job.get("issues") else []
    job["max_attempts"] = MAX_ATTEMPTS
    return job


# ── Check (Überprüfung) ───────────────────────────────────────────────────────

def _parse_number(value):
    """Return value as float, accepting '13,5 %' style strings; None if empty.

    Raises ValueError for anything that is not a number.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise ValueError(value)
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("%", "").replace(",", ".").strip()
    return float(text)


def validate_label_fields(fields, wine_types, current_year=None):
    """Check AI-extracted label fields before they may become a wine.

    Rules: name is required; vintage is empty or a year between 1900 and the
    current year; wine_type is one of wine_types (case is normalized);
    alcohol_pct is empty or between 0 and 25.

    Returns (fields, issues). fields is a cleaned copy: invalid values are
    cleared so they never reach the form, and the original value is kept in
    the issue. issues is a list of {"field", "code", "value"} dicts; empty
    means the check passed.
    """
    current_year = current_year or date.today().year
    out = dict(fields) if isinstance(fields, dict) else {}
    issues = []

    def issue(field, code, value=None):
        issues.append({"field": field, "code": code, "value": value})

    name = str(out.get("name") or "").strip()
    out["name"] = name
    if not name:
        issue("name", "name_missing")

    raw_year = out.get("vintage")
    try:
        year = _parse_number(raw_year)
        if year is not None and (year != int(year) or not MIN_VINTAGE <= year <= current_year):
            raise ValueError(raw_year)
        out["vintage"] = int(year) if year is not None else None
    except (ValueError, TypeError, OverflowError):
        out["vintage"] = None
        issue("year", "year_invalid", raw_year)

    raw_type = str(out.get("wine_type") or "").strip()
    canonical = {t.casefold(): t for t in wine_types}
    if not raw_type:
        out["wine_type"] = ""
        issue("type", "type_missing")
    elif raw_type.casefold() in canonical:
        out["wine_type"] = canonical[raw_type.casefold()]
    else:
        out["wine_type"] = ""
        issue("type", "type_invalid", raw_type)

    raw_alcohol = out.get("alcohol_pct")
    try:
        alcohol = _parse_number(raw_alcohol)
        if alcohol is not None and not 0 <= alcohol <= MAX_ALCOHOL:
            raise ValueError(raw_alcohol)
        out["alcohol_pct"] = alcohol
    except (ValueError, TypeError):
        out["alcohol_pct"] = None
        issue("alcohol_pct", "alcohol_invalid", raw_alcohol)

    return out, issues


# ── Worker ────────────────────────────────────────────────────────────────────

def process_next_job(db_path, analyze, wine_types, sleep=time.sleep, retry_delay=RETRY_DELAY):
    """Analyze the oldest queued job, with retries. Returns False if none waits.

    analyze(image_filename) returns the raw AI fields dict or raises.
    """
    with closing(sqlite3.connect(db_path)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute(
            "SELECT * FROM label_jobs WHERE status=? ORDER BY id LIMIT 1", (STATUS_QUEUED,)
        ).fetchone()
        if not row:
            return False
        job_id, attempts = row["id"], row["attempts"]

        def update(**cols):
            cols["updated"] = _now()
            db.execute(f"UPDATE label_jobs SET {', '.join(f'{c}=?' for c in cols)} WHERE id=?",
                       [*cols.values(), job_id])
            db.commit()

        def still_exists():
            return db.execute("SELECT 1 FROM label_jobs WHERE id=?", (job_id,)).fetchone()

        while True:
            if attempts >= MAX_ATTEMPTS:
                update(status=STATUS_FAILED, error=row["error"] or "interrupted")
                return True
            attempts += 1
            update(status=STATUS_RUNNING, attempts=attempts)
            try:
                fields = analyze(row["image"])
                break
            except Exception as e:  # any provider, network or parse error
                error = str(e) or e.__class__.__name__
                log.warning("Label job %s attempt %s/%s failed: %s", job_id, attempts, MAX_ATTEMPTS, error)
                if attempts >= MAX_ATTEMPTS:
                    update(status=STATUS_FAILED, error=error)
                    return True
                update(error=error)
                sleep(retry_delay)
                if not still_exists():  # discarded while waiting
                    return True

        update(status=STATUS_DONE, fields=json.dumps(fields), error=None)
        checked, issues = validate_label_fields(fields, wine_types)
        update(status=STATUS_CHECKED_WARNINGS if issues else STATUS_CHECKED,
               fields=json.dumps(checked), issues=json.dumps(issues))
        return True


class LabelQueueWorker:
    """One daemon thread that drains the queue; wake() after adding a job."""

    def __init__(self, process, idle_wait=5):
        self._process = process
        self._idle_wait = idle_wait
        self._event = threading.Event()
        self._thread = None
        self._lock = threading.Lock()

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, name="label-queue", daemon=True)
            self._thread.start()

    def wake(self):
        self._event.set()

    def _run(self):
        while True:
            try:
                while self._process():
                    pass
            except Exception:
                log.exception("Label queue worker error")
            self._event.wait(self._idle_wait)
            self._event.clear()
