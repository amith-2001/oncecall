"""The action log: what we were about to do, written before we do it."""

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

from oncecall.db import transaction

State = Literal["started", "done", "failed", "unknown"]


class KeyConflict(Exception):
    """This key already belongs to an action with different details."""


class LogInUse(Exception):
    """Another gateway already holds this log."""


@dataclass(frozen=True)
class Entry:
    key: str
    tool: str
    args: dict
    state: State
    result: dict | None


class ActionLog:
    """One gateway at a time may hold a log. The operating system frees it if that gateway dies."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._hold = sqlite3.connect(f"{self.path}.lock", timeout=0, isolation_level=None)
        try:
            self._hold.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as e:
            self._hold.close()
            raise LogInUse(f"{self.path} is held by another gateway") from e
        with transaction(self.path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS actions (key TEXT PRIMARY KEY, tool TEXT NOT NULL,"
                " args TEXT NOT NULL, state TEXT NOT NULL, result TEXT,"
                " started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, finished_at TEXT)"
            )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def close(self) -> None:
        self._hold.close()

    def get(self, key: str) -> Entry | None:
        with transaction(self.path) as db:
            return self._read(db, key)

    def start(self, key: str, tool: str, args: dict) -> Entry:
        """Record the intent, or return what is already known about this key."""
        with transaction(self.path) as db:
            db.execute(
                "INSERT OR IGNORE INTO actions (key, tool, args, state) VALUES (?, ?, ?, 'started')",
                (key, tool, _canonical(args)),
            )
            entry = self._read(db, key)
        if (entry.tool, entry.args) != (tool, args):
            raise KeyConflict(f"{key} was already used for {entry.tool} {entry.args}")
        return entry

    def finish(self, key: str, state: State, result: dict | None) -> None:
        with transaction(self.path) as db:
            entry = self._read(db, key)
            if entry.state in ("done", "failed"):
                raise ValueError(f"{key} is already {entry.state}")
            db.execute(
                "UPDATE actions SET state = ?, result = ?, finished_at = CURRENT_TIMESTAMP WHERE key = ?",
                (state, None if result is None else json.dumps(result), key),
            )

    @staticmethod
    def _read(db: sqlite3.Connection, key: str) -> Entry | None:
        row = db.execute("SELECT * FROM actions WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        result = json.loads(row["result"]) if row["result"] else None
        return Entry(row["key"], row["tool"], json.loads(row["args"]), row["state"], result)


def _canonical(args: dict) -> str:
    return json.dumps(args, sort_keys=True)
