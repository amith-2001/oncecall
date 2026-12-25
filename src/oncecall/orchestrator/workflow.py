"""Owns a call: plan, read back, act, and pick up again after a crash."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from oncecall import failpoints
from oncecall.agents import voice
from oncecall.agents.action import ActionAgent, Plan
from oncecall.gateway.core import Outcome
from oncecall.orchestrator.store import SavedAction, Store

RECENT = 24 * 3600


class GatewayDown(Exception):
    """No answer from the gateway, even after retrying."""


class GatewayPort(Protocol):
    async def cards(self, customer_id: str) -> list[dict]: ...
    async def act(self, tool: str, args: dict, key: str) -> Outcome: ...


@dataclass(frozen=True)
class Reply:
    """`claims` is what the text says about each action, so tests can check it against the ledger."""

    kind: Literal["confirm", "already", "outcome", "clarify", "withdrawn", "unavailable"]
    text: str
    request_id: str | None = None
    claims: dict[str, str] = field(default_factory=dict)


class Orchestrator:
    PATIENCE = (0.5, 1, 2)
    """Seconds between checks on an unclear action before telling the caller we don't know."""

    def __init__(self, store: Store, gateway: GatewayPort, agent: ActionAgent,
                 now: Callable[[], float] = time.time,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self.store = store
        self.gateway = gateway
        self.agent = agent
        self.now = now
        self.sleep = sleep

    async def ask(self, call_id: str, customer_id: str, text: str, plan: Plan | None = None) -> Reply:
        """Work out what the caller wants, unless `plan` says, and read it back. Nothing new is done yet."""
        await self.resume(customer_id)
        try:
            cards = await self.gateway.cards(customer_id)
        except GatewayDown:
            return Reply("unavailable", voice.UNAVAILABLE)
        plan = plan or await self.agent.plan(text, cards)
        owned = {c["card_id"]: c for c in cards}
        if not plan.actions or any(a.card_id not in owned for a in plan.actions):
            return Reply("clarify", voice.CLARIFY)

        earlier = {(a.tool, a.account_id): a for a in self.store.recent(customer_id, self.now() - RECENT)}
        targets = [(a.tool, owned[a.card_id]) for a in plan.actions]
        fresh = [t for t in targets if (t[0], t[1]["account_id"]) not in earlier]
        repeats = [t for t in targets if t not in fresh]
        before = [earlier[tool, card["account_id"]] for tool, card in repeats]

        unsettled = [a for a in before if a.state != "done"]
        if unsettled:
            return Reply("outcome", voice.outcome(unsettled), claims=_claims(unsettled))
        if not fresh:
            # Cancelling a cancelled card can never be what they want.
            fresh = [t for t in repeats if not (t[0] == "cancel_card" and t[1]["status"] == "cancelled")]
            request_id = self._save(call_id, customer_id, text, fresh)
            when = voice.ago(self.now() - max(a.confirmed_at for a in before))
            said = voice.already(before, when, self.store.actions(request_id))
            return Reply("already", said, request_id, _claims(before))
        request_id = self._save(call_id, customer_id, text, fresh)
        return Reply("confirm", voice.read_back(self.store.actions(request_id), before), request_id, _claims(before))

    async def confirm(self, request_id: str) -> Reply:
        """The caller said yes."""
        self.store.confirm(request_id, self.now())
        failpoints.hit("orch.after_confirm")
        return await self._run(request_id, self.PATIENCE)

    async def withdraw(self, request_id: str) -> Reply:
        """The caller said "wait, no". Stop what hasn't been sent and be honest about the rest."""
        self.store.withdraw(request_id)
        actions = self.store.actions(request_id)
        if all(a.state == "withdrawn" for a in actions):
            return Reply("withdrawn", voice.NOTHING_DONE, request_id, _claims(actions))
        return Reply("withdrawn", voice.afterwards(actions), request_id, _claims(actions))

    async def resume(self, customer_id: str | None = None) -> list[Reply]:
        """Finish every confirmed request a crash or outage left open. Checks each one once."""
        return [await self._run(request_id, ()) for request_id in self.store.unfinished(customer_id)]

    def _save(self, call_id: str, customer_id: str, text: str, targets: list[tuple[str, dict]]) -> str:
        request_id = self.store.save_plan(call_id, customer_id, text, targets)
        failpoints.hit("orch.after_plan")
        return request_id

    async def _run(self, request_id: str, patience: Sequence[float]) -> Reply:
        for action in self.store.actions(request_id):
            if not self.store.claim(action):
                continue
            failpoints.hit(f"orch.before_action_{action.idx}")
            out = await self._act(action, patience)
            failpoints.hit(f"orch.after_action_{action.idx}")
            self.store.finish(action, out.status, out.result)
        failpoints.hit("orch.before_reply")
        actions = self.store.actions(request_id)
        if all(a.state == "withdrawn" for a in actions):
            return Reply("withdrawn", voice.NOTHING_DONE, request_id, _claims(actions))
        return Reply("outcome", voice.outcome(actions), request_id, _claims(actions))

    async def _act(self, action: SavedAction, patience: Sequence[float]) -> Outcome:
        """Asking again is safe: the key is the same, so the gateway checks before it sends."""
        try:
            out = await self.gateway.act(action.tool, {"card_id": action.card_id}, action.key)
            for seconds in patience:
                if out.status != "unknown" or not out.may_settle:
                    break
                await self.sleep(seconds)
                out = await self.gateway.act(action.tool, {"card_id": action.card_id}, action.key)
            return out
        except GatewayDown:
            return Outcome("unknown")


def _claims(actions: list[SavedAction]) -> dict[str, str]:
    several = len({a.tool for a in actions}) < len(actions)
    return {f"{a.tool}:{a.last4}" if several else a.tool: a.state for a in actions}
