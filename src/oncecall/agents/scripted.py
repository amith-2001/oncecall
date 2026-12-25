"""Keyword rules instead of a model, so tests are free and always behave the same."""

import re

from oncecall.agents.action import ScriptedActionAgent
from oncecall.agents.listener import Heard
from oncecall.voice.listening import quick

QUESTIONS = {r"\b(which|what) cards\b": "cards", r"what can you": "abilities", r"what (have|did) you": "done_so_far",
             r"\b(person|human)\b": "person", r"\bhow long\b": "delivery", r"^(how|when|why|what)\b": "other"}


class ScriptedListener:
    async def understand(self, text: str, *, cards: list[dict], agent_said: str, waiting: bool) -> Heard:
        said = text.lower()
        if meaning := quick(text):
            return Heard(intent=meaning, actions=[], topic="other")
        if re.search(r"\b(bye|goodbye)\b", said):
            return Heard(intent="goodbye", actions=[], topic="other")
        for pattern, topic in QUESTIONS.items():
            if re.search(pattern, said):
                return Heard(intent="question", actions=[], topic=topic)
        plan = await ScriptedActionAgent().plan(text, cards)
        return Heard(intent="act" if plan.actions else "unclear", actions=plan.actions, topic="other")
