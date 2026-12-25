"""The model's answer is untrusted input. No network here."""

import asyncio
from types import SimpleNamespace

import pytest

from oncecall.agents.action import Action, Plan
from oncecall.agents.openai_agent import OpenAIActionAgent

CARDS = [{"card_id": "card-1", "customer_id": "cust-ana", "account_id": "acct-1", "last4": "1234", "status": "active"}]


class FakeClient:
    def __init__(self, parsed):
        self.parsed = parsed
        self.sent = None
        self.responses = SimpleNamespace(parse=self._parse)

    async def _parse(self, **kwargs):
        self.sent = kwargs
        return SimpleNamespace(output_parsed=self.parsed)


def test_returns_the_models_plan():
    plan = Plan(actions=[Action(tool="cancel_card", card_id="card-1")])
    agent = OpenAIActionAgent("some-model", FakeClient(plan))
    assert asyncio.run(agent.plan("cancel it", CARDS)) == plan


def test_an_answer_that_does_not_fit_becomes_no_action():
    agent = OpenAIActionAgent("some-model", FakeClient(None))
    assert asyncio.run(agent.plan("cancel it", CARDS)).actions == []


def test_the_model_sees_only_what_it_needs():
    client = FakeClient(Plan(actions=[]))
    asyncio.run(OpenAIActionAgent("some-model", client).plan("cancel it", CARDS))
    sent = str(client.sent["input"])
    assert "card-1" in sent and "1234" in sent
    assert "cust-ana" not in sent and "acct-1" not in sent


def test_repeated_actions_from_the_model_collapse_to_one():
    twice = Action(tool="issue_replacement", card_id="card-1")
    assert len(Plan(actions=[twice, twice]).actions) == 1


def test_unknown_tools_are_rejected():
    with pytest.raises(ValueError):
        Action(tool="transfer_money", card_id="card-1")
