import json
import sqlite3
from contextlib import closing
from pathlib import Path


def read_view(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='review_view'").fetchone():
            return {}
        row = db.execute("SELECT settings FROM review_view WHERE id=1").fetchone()
        return json.loads(row[0]) if row else {}


def save_view(path, view):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS review_view (id INTEGER PRIMARY KEY CHECK(id=1), settings TEXT NOT NULL)")
        db.execute("INSERT OR REPLACE INTO review_view VALUES (1, ?)", (json.dumps(view, ensure_ascii=False),))
