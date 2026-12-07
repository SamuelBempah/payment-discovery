import json
import os
import sqlite3
from contextlib import closing

from .paths import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company TEXT NOT NULL,
    website TEXT NOT NULL,
    status TEXT NOT NULL,
    channel TEXT NOT NULL,
    methods INTEGER NOT NULL,
    created TEXT NOT NULL,
    result TEXT NOT NULL
)
"""


def _connect():
    connection = sqlite3.connect(os.path.join(data_dir(), "history.db"))
    connection.row_factory = sqlite3.Row
    connection.execute(SCHEMA)
    return connection


def save_run(result):
    with closing(_connect()) as db:
        cursor = db.execute(
            "INSERT INTO runs (company, website, status, channel, methods, created, result) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (result["company"], result["website"], result["status"], result["channel"],
             len(result["methods"]), result["created"], json.dumps(result)),
        )
        db.commit()
        return cursor.lastrowid


def list_runs():
    with closing(_connect()) as db:
        rows = db.execute(
            "SELECT id, company, website, status, channel, methods, created "
            "FROM runs ORDER BY id DESC LIMIT 500"
        ).fetchall()
    return [dict(row) for row in rows]


def get_run(run_id):
    with closing(_connect()) as db:
        row = db.execute("SELECT id, result FROM runs WHERE id = ?", (run_id,)).fetchone()
    if not row:
        return None
    result = json.loads(row["result"])
    result["id"] = row["id"]
    return result


def delete_run(run_id):
    with closing(_connect()) as db:
        db.execute("DELETE FROM runs WHERE id = ?", (run_id,))
        db.commit()
