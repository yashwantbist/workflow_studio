"""Local demonstration memory and wall-clock scheduling."""

import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
HOME = Path(os.getenv("STUDIO_HOME", Path.home() / ".ai-workflow-studio" / "studio-v2"))
MEDIA = HOME / "videos"
MEDIA.mkdir(parents=True, exist_ok=True, mode=0o700)
DB = HOME / "memory.sqlite3"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def next_time(spec, after=None):
    """Look forward in real minutes. Skip nonexistent times and repeated fall-back slots."""
    zone = ZoneInfo(spec["zone"])
    hour, minute = map(int, spec["time"].split(":"))
    frequency = spec["frequency"]
    if frequency not in {"hourly", "daily", "weekdays"} or not (
        0 <= hour < 24 and 0 <= minute < 60
    ):
        raise ValueError("Invalid schedule")
    start = (
        (after or datetime.now(timezone.utc))
        .astimezone(timezone.utc)
        .replace(second=0, microsecond=0)
    )
    for offset in range(1, 60 * 24 * 5):
        instant = start + timedelta(minutes=offset)
        local = instant.astimezone(zone)
        if local.minute != minute or local.fold:
            continue
        if frequency != "hourly" and local.hour != hour:
            continue
        if frequency == "weekdays" and local.weekday() >= 5:
            continue
        return instant.isoformat(timespec="seconds")
    raise ValueError("No next occurrence")


def init():
    with closing(sqlite3.connect(DB)) as conn, conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS items(kind TEXT, id TEXT PRIMARY KEY, data TEXT)"
        )


def put(kind, item):
    with closing(sqlite3.connect(DB)) as conn, conn:
        conn.execute(
            "INSERT OR REPLACE INTO items VALUES(?,?,?)",
            (kind, item["id"], json.dumps(item)),
        )
    return item


def put_many(kind, items):
    """Publish a plan or a group of learned phrases atomically."""
    with closing(sqlite3.connect(DB)) as conn, conn:
        conn.executemany(
            "INSERT OR REPLACE INTO items VALUES(?,?,?)",
            [(kind, item["id"], json.dumps(item)) for item in items],
        )


def get(kind, key):
    with closing(sqlite3.connect(DB)) as conn:
        row = conn.execute(
            "SELECT data FROM items WHERE kind=? AND id=?", (kind, key)
        ).fetchone()
        return json.loads(row[0]) if row else None


def all_items(kind):
    with closing(sqlite3.connect(DB)) as conn:
        rows = conn.execute(
            "SELECT data FROM items WHERE kind=? ORDER BY rowid DESC", (kind,)
        )
        return sorted(
            (json.loads(r[0]) for r in rows), key=lambda x: x["created"], reverse=True
        )


def remove(key):
    with closing(sqlite3.connect(DB)) as conn, conn:
        conn.execute("DELETE FROM items WHERE id=?", (key,))


def learn(events):
    """Collapse scroll bursts and redundant focus actions, retaining evidence timestamps."""
    steps = []
    for e in events:
        prev = steps[-1] if steps else {}
        delta = e["ms"] - prev.get("ms", 0)
        if e["kind"] == prev.get("kind") == "scroll" and delta < 1200:
            steps.pop()
        elif (
            e["kind"] in ("fill", "select")
            and prev.get("kind") in ("click", e["kind"])
            and prev.get("target") == e["target"]
        ):
            steps.pop()
        steps.append(e)
    return steps
