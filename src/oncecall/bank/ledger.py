"""A made-up bank. Its ledger is the truth every test counts against."""

import json
import sqlite3
from pathlib import Path
from typing import Literal

from oncecall.db import transaction

Mode = Literal["native_key", "lookup", "none"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
    card_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, account_id TEXT NOT NULL,
    last4 TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS effects (
    id INTEGER PRIMARY KEY, tool TEXT NOT NULL, card_id TEXT NOT NULL,
    key TEXT, result TEXT NOT NULL, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
"""


class BankRefusal(Exception):
    """The bank understood the request and said no. Nothing changed."""


class Ledger:
    """`native_key` honours a key, `lookup` only records it, `none` ignores it."""

    def __init__(self, path: str | Path, mode: Mode = "native_key") -> None:
        self.path = path
        self.mode = mode
        with transaction(path) as db:
            for statement in SCHEMA.split(";"):
                db.execute(statement)
            db.execute(
                "INSERT OR IGNORE INTO cards VALUES ('card-1', 'cust-ana', 'acct-1', '1234', 'active')"
            )

    def cards(self, customer_id: str) -> list[dict]:
        with transaction(self.path) as db:
            rows = db.execute("SELECT * FROM cards WHERE customer_id = ? ORDER BY rowid", (customer_id,))
            return [dict(r) for r in rows]

    def cancel_card(self, card_id: str, key: str | None) -> dict:
        def act(db: sqlite3.Connection, card: sqlite3.Row) -> dict:
            if card["status"] == "cancelled":
                raise BankRefusal(f"card ending {card['last4']} is already cancelled")
            db.execute("UPDATE cards SET status = 'cancelled' WHERE card_id = ?", (card_id,))
            return {"card_id": card_id, "last4": card["last4"], "status": "cancelled"}

        return self._act("cancel_card", card_id, key, act)

    def issue_replacement(self, card_id: str, key: str | None) -> dict:
        def act(db: sqlite3.Connection, card: sqlite3.Row) -> dict:
            number = db.execute("SELECT COUNT(*) FROM cards").fetchone()[0] + 1
            new = {"card_id": f"card-{number}", "last4": str(5000 + number), "status": "issued"}
            db.execute(
                "INSERT INTO cards VALUES (?, ?, ?, ?, ?)",
                (new["card_id"], card["customer_id"], card["account_id"], new["last4"], new["status"]),
            )
            return new

        return self._act("issue_replacement", card_id, key, act)

    def find_action(self, key: str) -> dict:
        if self.mode == "none":
            return {"supported": False, "found": False, "result": None}
        with transaction(self.path) as db:
            row = db.execute("SELECT result FROM effects WHERE key = ? ORDER BY id", (key,)).fetchone()
        return {"supported": True, "found": row is not None, "result": json.loads(row["result"]) if row else None}

    def effects(self) -> list[dict]:
        with transaction(self.path) as db:
            return [dict(r) for r in db.execute("SELECT * FROM effects ORDER BY id")]

    def _act(self, tool: str, card_id: str, key: str | None, act) -> dict:
        with transaction(self.path) as db:
            if key and self.mode == "native_key":
                seen = db.execute("SELECT * FROM effects WHERE key = ?", (key,)).fetchone()
                if seen and (seen["tool"], seen["card_id"]) != (tool, card_id):
                    raise BankRefusal("that key was already used for a different action")
                if seen:
                    return json.loads(seen["result"])
            card = db.execute("SELECT * FROM cards WHERE card_id = ?", (card_id,)).fetchone()
            if card is None:
                raise BankRefusal(f"no such card: {card_id}")
            result = act(db, card)
            db.execute(
                "INSERT INTO effects (tool, card_id, key, result) VALUES (?, ?, ?, ?)",
                (tool, card_id, None if self.mode == "none" else key, json.dumps(result)),
            )
            return result
