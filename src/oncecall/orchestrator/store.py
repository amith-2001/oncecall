"""Saved requests and their actions, so any restart can pick up where the last one stopped."""

import json
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path

from oncecall.db import transaction

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY, call_id TEXT NOT NULL, customer_id TEXT NOT NULL,
    text TEXT NOT NULL, state TEXT NOT NULL, confirmed_at REAL,
    told INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS actions (
    request_id TEXT NOT NULL, idx INTEGER NOT NULL, tool TEXT NOT NULL, card_id TEXT NOT NULL,
    account_id TEXT NOT NULL, last4 TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'todo', result TEXT,
    PRIMARY KEY (request_id, idx));
"""


@dataclass(frozen=True)
class SavedAction:
    request_id: str
    idx: int
    tool: str
    card_id: str
    account_id: str
    last4: str
    state: str = "todo"
    result: dict | None = None
    confirmed_at: float | None = None

    @property
    def key(self) -> str:
        """The same for every retry of this action, and for no other action."""
        return f"{self.request_id}:{self.idx}"


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = path
        with transaction(path) as db:
            for statement in SCHEMA.split(";"):
                db.execute(statement)

    def save_plan(self, call_id: str, customer_id: str, text: str, targets: list[tuple[str, dict]]) -> str:
        """`targets` pairs each tool with the card it applies to."""
        request_id = uuid.uuid4().hex[:12]
        with transaction(self.path) as db:
            db.execute("INSERT INTO requests (id, call_id, customer_id, text, state) VALUES (?, ?, ?, ?, 'planned')",
                       (request_id, call_id, customer_id, text))
            for i, (tool, card) in enumerate(targets):
                db.execute(
                    "INSERT INTO actions (request_id, idx, tool, card_id, account_id, last4) VALUES (?, ?, ?, ?, ?, ?)",
                    (request_id, i, tool, card["card_id"], card["account_id"], card["last4"]))
        return request_id

    def confirm(self, request_id: str, now: float) -> None:
        """Only a planned request can be confirmed; a withdrawn one stays withdrawn."""
        with transaction(self.path) as db:
            db.execute("UPDATE requests SET state = 'confirmed', confirmed_at = ?"
                       " WHERE id = ? AND state = 'planned'", (now, request_id))

    def withdraw(self, request_id: str) -> None:
        """Stop everything that hasn't been sent yet."""
        with transaction(self.path) as db:
            db.execute("UPDATE requests SET state = 'withdrawn' WHERE id = ? AND state = 'planned'", (request_id,))
            db.execute("UPDATE actions SET state = 'withdrawn' WHERE request_id = ? AND state = 'todo'", (request_id,))

    def claim(self, action: SavedAction) -> bool:
        """Mark an action as being sent. False if it was withdrawn or is already settled."""
        with transaction(self.path) as db:
            changed = db.execute(
                "UPDATE actions SET state = 'sending' WHERE request_id = ? AND idx = ?"
                " AND state IN ('todo', 'sending', 'unknown')"
                " AND (SELECT state FROM requests WHERE id = request_id) = 'confirmed'",
                (action.request_id, action.idx))
            return changed.rowcount == 1

    def finish(self, action: SavedAction, state: str, result: dict | None) -> None:
        with transaction(self.path) as db:
            db.execute("UPDATE actions SET state = ?, result = ? WHERE request_id = ? AND idx = ?",
                       (state, None if result is None else json.dumps(result), action.request_id, action.idx))

    def actions(self, request_id: str) -> list[SavedAction]:
        return self._actions("a.request_id = ?", (request_id,))

    def recent(self, customer_id: str, since: float) -> list[SavedAction]:
        """Actions this customer confirmed since then that happened, or may have."""
        return self._actions(
            "r.customer_id = ? AND r.confirmed_at >= ? AND a.state IN ('done', 'sending', 'unknown')",
            (customer_id, since))

    def unfinished(self, customer_id: str | None = None) -> list[str]:
        with transaction(self.path) as db:
            rows = db.execute(
                "SELECT DISTINCT r.id FROM requests r JOIN actions a ON a.request_id = r.id"
                " WHERE r.state = 'confirmed' AND a.state IN ('todo', 'sending', 'unknown')"
                " AND (? IS NULL OR r.customer_id = ?) ORDER BY r.rowid", (customer_id, customer_id))
            return [r["id"] for r in rows]

    def pending(self, call_id: str) -> str | None:
        """The request this call read back last, if the caller hasn't answered yet."""
        with transaction(self.path) as db:
            row = db.execute("SELECT id, state FROM requests WHERE call_id = ? ORDER BY rowid DESC LIMIT 1",
                             (call_id,)).fetchone()
        return row["id"] if row and row["state"] == "planned" and self.actions(row["id"]) else None

    def untold(self, customer_id: str) -> list[str]:
        """Confirmed requests whose outcome the caller never heard."""
        with transaction(self.path) as db:
            rows = db.execute("SELECT id FROM requests WHERE customer_id = ? AND state = 'confirmed' AND told = 0"
                              " ORDER BY rowid", (customer_id,))
            return [r["id"] for r in rows]

    def mark_told(self, request_id: str) -> None:
        """The caller heard the outcome. "I don't know yet" isn't one, so it stays untold."""
        with transaction(self.path) as db:
            db.execute("UPDATE requests SET told = 1 WHERE id = ? AND NOT EXISTS (SELECT 1 FROM actions"
                       " WHERE request_id = requests.id AND state IN ('todo', 'sending', 'unknown'))", (request_id,))

    def _actions(self, where: str, values: tuple) -> list[SavedAction]:
        with transaction(self.path) as db:
            rows = db.execute(
                "SELECT a.*, r.confirmed_at FROM actions a JOIN requests r ON r.id = a.request_id"
                f" WHERE {where} ORDER BY r.confirmed_at, r.rowid, a.idx", values).fetchall()
        return [_action(r) for r in rows]


def _action(row: sqlite3.Row) -> SavedAction:
    fields = dict(row)
    fields["result"] = json.loads(fields["result"]) if fields["result"] else None
    return SavedAction(**fields)
