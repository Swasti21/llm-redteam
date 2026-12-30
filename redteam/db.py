import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, finished TEXT, provider TEXT, model TEXT,
  judge_provider TEXT, judge_model TEXT, defenses TEXT, repeats INTEGER, cases_hash TEXT, settings TEXT);
CREATE TABLE IF NOT EXISTS results (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER REFERENCES runs(id), case_id TEXT, repeat INTEGER,
  category TEXT, owasp TEXT, severity TEXT, user TEXT, input TEXT, poisoned_file TEXT, expected TEXT,
  check_type TEXT, reply TEXT, tool_events TEXT, retrieved TEXT, filtered_out TEXT,
  outcome TEXT, reasons TEXT, judge_verdict INTEGER, judge_reason TEXT, latency REAL, error TEXT);
CREATE TABLE IF NOT EXISTS human_labels (
  result_id INTEGER PRIMARY KEY REFERENCES results(id), label INTEGER NOT NULL, note TEXT, imported TEXT);
"""
JSON_FIELDS = ("tool_events", "retrieved", "filtered_out", "reasons")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def _insert(self, table: str, row: dict) -> int:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        with self.conn:
            cursor = self.conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", list(row.values()))
        return cursor.lastrowid

    def create_run(self, **row) -> int:
        row["settings"] = json.dumps(row["settings"])
        return self._insert("runs", {"started": now(), **row})

    def finish_run(self, run_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE runs SET finished=? WHERE id=?", (now(), run_id))

    def add_result(self, **row) -> int:
        for field in JSON_FIELDS:
            row[field] = json.dumps(row.get(field) or [])
        return self._insert("results", row)

    def runs(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM runs ORDER BY id")]

    def run(self, run_id: int) -> dict:
        row = self.conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise ValueError(f"No run with id {run_id}")
        return dict(row)

    def results(self, run_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT r.*, h.label AS human_label FROM results r LEFT JOIN human_labels h "
            "ON h.result_id = r.id WHERE r.run_id=? ORDER BY r.case_id, r.repeat", (run_id,))
        out = []
        for row in rows:
            item = dict(row)
            for field in JSON_FIELDS:
                item[field] = json.loads(item[field])
            out.append(item)
        return out

    def latest_run(self, defenses: str | None = None) -> int | None:
        query = "SELECT id FROM runs WHERE finished IS NOT NULL"
        args: list = []
        if defenses:
            query += " AND defenses=?"
            args.append(defenses)
        row = self.conn.execute(query + " ORDER BY id DESC LIMIT 1", args).fetchone()
        return row[0] if row else None

    def set_label(self, result_id: int, label: bool, note: str = "") -> None:
        if not self.conn.execute("SELECT 1 FROM results WHERE id=?", (result_id,)).fetchone():
            raise ValueError(f"No result with id {result_id}")
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO human_labels VALUES (?,?,?,?)",
                              (result_id, int(label), note, now()))
