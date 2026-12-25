"""What the caller meant by their last sentence. Deciding this never does anything."""

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, field_validator

from oncecall.agents.action import Action


class Heard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["act", "yes", "no", "question", "goodbye", "unclear"]
    actions: list[Action]
    topic: Literal["cards", "done_so_far", "abilities", "delivery", "person", "other"]

    @field_validator("actions")
    @classmethod
    def _no_exact_repeats(cls, actions: list[Action]) -> list[Action]:
        return list(dict.fromkeys(actions))


class Listener(Protocol):
    async def understand(self, text: str, *, cards: list[dict], agent_said: str, waiting: bool) -> Heard: ...
