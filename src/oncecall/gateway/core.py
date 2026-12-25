"""Decides, for every action, whether to send it, replay it or admit we don't know."""

import asyncio
from dataclasses import dataclass, replace
from typing import Literal, Protocol

from oncecall import failpoints
from oncecall.bank.ledger import Mode
from oncecall.gateway.log import ActionLog, KeyConflict


class NoAnswer(Exception):
    """The bank didn't give a clear answer. The action may or may not have happened."""


class BankSaidNo(Exception):
    """The bank refused. The action definitely did not happen."""


class KeyRequired(Exception):
    """An action arrived without a key, so a retry could never be recognised."""


@dataclass(frozen=True)
class Outcome:
    status: Literal["done", "failed", "unknown"]
    result: dict | None = None
    replayed: bool = False
    may_settle: bool = True
    """For `unknown`: whether asking again later could give a clear answer."""


class Bank(Protocol):
    async def act(self, tool: str, args: dict, key: str) -> dict: ...
    async def find(self, key: str) -> dict: ...


class Checker:
    """Asks the bank whether an action landed. It never changes anything."""

    def __init__(self, bank: Bank) -> None:
        self.bank = bank

    async def look(self, key: str) -> tuple[Literal["landed", "absent", "no_answer", "unsupported"], dict | None]:
        try:
            answer = await self.bank.find(key)
        except NoAnswer:
            return "no_answer", None
        if not answer["supported"]:
            return "unsupported", None
        return ("landed", answer["result"]) if answer["found"] else ("absent", None)


class Gateway:
    MAX_SENDS = 3

    def __init__(self, log: ActionLog, bank: Bank, mode: Mode) -> None:
        self.log = log
        self.bank = bank
        self.mode = mode
        self.checker = Checker(bank)
        self._running: dict[str, tuple[str, dict, asyncio.Task[Outcome]]] = {}

    async def call(self, tool: str, args: dict, key: str | None) -> Outcome:
        """Run an action once. Simultaneous retries share one attempt.

        The attempt keeps going if the caller hangs up, because the action doesn't depend on them.
        """
        if not key:
            raise KeyRequired(f"{tool} needs a key")
        if key in self._running:
            running_tool, running_args, task = self._running[key]
            if (running_tool, running_args) != (tool, args):
                raise KeyConflict(f"{key} is in use for {running_tool} {running_args}")
            return replace(await asyncio.shield(task), replayed=True)
        task = asyncio.create_task(self._run(tool, args, key))
        self._running[key] = (tool, args, task)
        task.add_done_callback(lambda t: (self._running.pop(key), t.cancelled() or t.exception()))
        return await asyncio.shield(task)

    async def _run(self, tool: str, args: dict, key: str) -> Outcome:
        failpoints.hit("gateway.before_started")
        before = self.log.get(key)
        entry = self.log.start(key, tool, args)
        if entry.state in ("done", "failed"):
            return Outcome(entry.state, entry.result, replayed=True)
        failpoints.hit("gateway.after_started")
        if before is not None:
            settled = await self._settle(key)
            if settled:
                return settled
        return await self._send(tool, args, key)

    async def _send(self, tool: str, args: dict, key: str) -> Outcome:
        for _ in range(self.MAX_SENDS):
            try:
                result = await self.bank.act(tool, args, key)
            except BankSaidNo as e:
                return self._finish(key, "failed", {"reason": str(e)})
            except NoAnswer:
                settled = await self._settle(key)
                if settled:
                    return settled
                continue
            failpoints.hit("gateway.after_bank")
            return self._finish(key, "done", result)
        return self._finish(key, "unknown", None)

    async def _settle(self, key: str) -> Outcome | None:
        """Resolve an unclear action. None means it is safe to send again."""
        found, result = await self.checker.look(key)
        if found == "landed":
            return self._finish(key, "done", result)
        if found == "absent" and self.mode == "native_key":
            return None
        return replace(self._finish(key, "unknown", None), may_settle=found != "unsupported")

    def _finish(self, key: str, status, result: dict | None) -> Outcome:
        self.log.finish(key, status, result)
        failpoints.hit("gateway.after_done")
        return Outcome(status, result)
