"""SQLite storage: runs, what was already sent, and the saved schedule."""
import json
import sqlite3
import time
from contextlib import contextmanager

from . import config
from .sources import same_headline

STALE_AFTER = 15 * 60       # a run with no update for this long has crashed
REMEMBER_FOR = 14 * 86400   # how long a sent story counts as "already sent"

TABLES = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, status TEXT NOT NULL,
    started REAL NOT NULL, updated REAL NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sent (url TEXT PRIMARY KEY, title TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Busy(RuntimeError):
    pass


@contextmanager
def connect():
    db = sqlite3.connect(config.DB_PATH, timeout=20, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        yield db
    finally:
        db.close()


def init() -> None:
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(TABLES)


def create_run(topic: str, trigger: str, count: int) -> dict:
    """Start a run. Only one can be active, even across separate programs."""
    now = time.time()
    run = {
        "topic": topic, "trigger": trigger, "count": count, "status": "running", "stage": "fetch",
        "message": "Searching for news", "error": "", "notes": [], "stories": [], "skipped": [],
        "started": now, "finished": None,
    }
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute(
                "SELECT id FROM runs WHERE status='running' AND updated > ?", (now - STALE_AFTER,)
            ).fetchone()
            if row:
                raise Busy("A run is already in progress")
            run["id"] = db.execute(
                "INSERT INTO runs (status, started, updated, data) VALUES ('running', ?, ?, '{}')", (now, now)
            ).lastrowid
            db.execute("UPDATE runs SET data=? WHERE id=?", (json.dumps(run), run["id"]))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
    return run


def save_run(run: dict) -> None:
    with connect() as db:
        db.execute(
            "UPDATE runs SET status=?, updated=?, data=? WHERE id=?",
            (run["status"], time.time(), json.dumps(run), run["id"]),
        )


def _load(row) -> dict:
    run = json.loads(row["data"])
    if row["status"] == "running" and row["updated"] < time.time() - STALE_AFTER:
        run.update(status="failed", error="This run stopped before it finished")
    return run


def get_run(run_id: int) -> dict | None:
    with connect() as db:
        row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    return _load(row) if row else None


def list_runs(limit: int = 30) -> list[dict]:
    with connect() as db:
        rows = db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    result = []
    for run in map(_load, rows):
        approved = [s for s in run["stories"] if s["status"] == "approved"]
        result.append({
            **{k: run[k] for k in ("id", "topic", "trigger", "status", "started")},
            "approved": len(approved),
            "sent": sum(bool(s["sent"]) for s in approved),
        })
    return result


def close_interrupted() -> None:
    """On dashboard start: its own unfinished runs can't still be going."""
    with connect() as db:
        rows = db.execute("SELECT * FROM runs WHERE status='running'").fetchall()
    for row in rows:
        run = json.loads(row["data"])
        if run.get("trigger") != "command":
            run.update(status="failed", finished=time.time(), error="The dashboard was closed during this run")
            save_run(run)


def mark_sent(story: dict) -> None:
    with connect() as db:
        db.execute("INSERT OR REPLACE INTO sent VALUES (?, ?, ?)", (story["url"], story["title"], time.time()))


def sent_checker():
    """Load recent sent stories once and return already_sent(url, title)."""
    with connect() as db:
        rows = db.execute("SELECT url, title FROM sent WHERE at > ?", (time.time() - REMEMBER_FOR,)).fetchall()
    urls, titles = {r["url"] for r in rows}, [r["title"] for r in rows]
    return lambda url, title: url in urls or any(same_headline(title, t, 0.8) for t in titles)


def get_schedule() -> dict:
    with connect() as db:
        row = db.execute("SELECT value FROM settings WHERE key='schedule'").fetchone()
    default = {"enabled": False, "day": "*", "time": "18:00", "topic": config.DEFAULT_TOPIC, "count": config.STORIES}
    return {**default, **(json.loads(row["value"]) if row else {})}


def set_schedule(schedule: dict) -> None:
    with connect() as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES ('schedule', ?)", (json.dumps(schedule),))
