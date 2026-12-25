"""Turns what the caller said into exact actions. It never chooses a key and never acts."""

import re
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, field_validator


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool: Literal["cancel_card", "issue_replacement"]
    card_id: str


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actions: list[Action]

    @field_validator("actions")
    @classmethod
    def _no_exact_repeats(cls, actions: list[Action]) -> list[Action]:
        return list(dict.fromkeys(actions))


class ActionAgent(Protocol):
    async def plan(self, text: str, cards: list[dict]) -> Plan: ...


class ScriptedActionAgent:
    """Keyword rules instead of a model, so tests are free and always behave the same."""

    async def plan(self, text: str, cards: list[dict]) -> Plan:
        if not cards:
            return Plan(actions=[])
        usable = [c for c in cards if c["status"] != "cancelled"] or cards
        card_id = usable[-1]["card_id"]
        words = set(re.findall(r"[a-z]+", text.lower()))
        actions = []
        if words & {"cancel", "block", "stop"}:
            actions.append(Action(tool="cancel_card", card_id=card_id))
        if words & {"new", "replace", "replacement", "another"}:
            actions.append(Action(tool="issue_replacement", card_id=card_id))
        return Plan(actions=actions)
