"""One caller, several ways for it to go wrong. The real ledger decides who is right."""

import asyncio

import pytest
from fakes import DirectBank, DirectGateway

from oncecall.agents.action import Action, Plan, ScriptedActionAgent
from oncecall.bank.ledger import Ledger
from oncecall.gateway.core import Gateway
from oncecall.gateway.log import ActionLog
from oncecall.orchestrator.store import Store
from oncecall.orchestrator.workflow import Orchestrator

BOTH = "Cancel my card and send a new one."
ANA = "cust-ana"


async def no_wait(seconds):
    pass


class Call:
    def __init__(self, tmp, log, agent=None, mode="native_key"):
        self.clock = 1_000_000.0
        self.ledger = Ledger(tmp / "bank.db", mode)
        self.bank = DirectBank(self.ledger)
        self.gateway = DirectGateway(Gateway(log, self.bank, mode), self.ledger)
        self.store = Store(tmp / "calls.db")
        self.agent = agent or ScriptedActionAgent()
        self.restart()

    def restart(self):
        """A fresh orchestrator over the same saved state, as after a crash."""
        self.orch = Orchestrator(self.store, self.gateway, self.agent, now=lambda: self.clock, sleep=no_wait)

    def ask(self, text, call_id="call-1"):
        return asyncio.run(self.orch.ask(call_id, ANA, text))

    def confirm(self, reply):
        return asyncio.run(self.orch.confirm(reply.request_id))

    def withdraw(self, reply):
        return asyncio.run(self.orch.withdraw(reply.request_id))

    def resume(self):
        return asyncio.run(self.orch.resume())

    def did(self):
        return [e["tool"] for e in self.ledger.effects()]


@pytest.fixture
def call(tmp_path):
    with ActionLog(tmp_path / "log.db") as log:
        yield Call(tmp_path, log)


def test_nothing_happens_until_the_caller_says_yes(call):
    reply = call.ask(BOTH)
    assert reply.kind == "confirm"
    assert "1234" in reply.text
    assert call.did() == []


def test_yes_does_both_actions_once(call):
    reply = call.confirm(call.ask(BOTH))
    assert (reply.kind, call.did()) == ("outcome", ["cancel_card", "issue_replacement"])
    assert reply.claims == {"cancel_card": "done", "issue_replacement": "done"}


def test_saying_yes_twice_changes_nothing_more(call):
    asked = call.ask(BOTH)
    call.confirm(asked)
    call.confirm(asked)
    assert call.did() == ["cancel_card", "issue_replacement"]


def test_restart_before_yes_sends_nothing(call):
    call.ask(BOTH)
    call.restart()
    assert (call.resume(), call.did()) == ([], [])


def test_gateway_down_is_reported_as_unknown_then_finished_later(call):
    asked = call.ask(BOTH)
    call.gateway.down = True
    reply = call.confirm(asked)
    assert set(reply.claims.values()) == {"unknown"}
    assert "don't know" in reply.text
    call.gateway.down = False
    call.restart()
    [later] = call.resume()
    assert set(later.claims.values()) == {"done"}
    assert call.did() == ["cancel_card", "issue_replacement"]


def test_resuming_never_asks_the_model_again(call):
    asked = call.ask(BOTH)
    call.gateway.down = True
    call.confirm(asked)
    call.gateway.down = False

    class Broken:
        async def plan(self, text, cards):
            raise AssertionError("the plan was saved; the model must not be asked again")
    call.agent = Broken()
    call.restart()
    assert len(call.resume()) == 1


def test_reworded_call_back_finds_the_earlier_request(call):
    call.confirm(call.ask(BOTH))
    call.clock += 240
    reply = call.ask("Hi, I need a replacement card.", call_id="call-2")
    assert reply.kind == "already"
    assert "5002" in reply.text and "4 minutes ago" in reply.text
    assert call.did() == ["cancel_card", "issue_replacement"]


def test_call_back_finishes_the_unfinished_request_first(call):
    asked = call.ask(BOTH)
    call.gateway.down = True
    call.confirm(asked)
    call.gateway.down = False
    reply = call.ask("Hello, did you send my new card?", call_id="call-2")
    assert reply.kind == "already"
    assert call.did() == ["cancel_card", "issue_replacement"]


def test_caller_who_really_wants_a_second_card_gets_it(call):
    call.confirm(call.ask(BOTH))
    call.confirm(call.ask("Send me another card.", call_id="call-2"))
    assert call.did().count("issue_replacement") == 2


def test_call_back_never_cancels_the_new_card_without_naming_it(call):
    call.confirm(call.ask(BOTH))
    reply = call.ask("Please cancel my card.", call_id="call-2")
    assert reply.kind == "already"
    assert "1234" in reply.text and "5002" in reply.text
    assert call.did().count("cancel_card") == 1


def test_only_the_missing_part_is_offered(call):
    call.confirm(call.ask("Cancel my card."))
    reply = call.ask(BOTH, call_id="call-2")
    assert reply.kind == "confirm"
    call.confirm(reply)
    assert call.did() == ["cancel_card", "issue_replacement"]


def test_the_same_request_next_week_is_a_new_request(call):
    call.confirm(call.ask("Send me a new card."))
    call.clock += 7 * 24 * 3600
    assert call.ask("Send me a new card.", call_id="call-2").kind == "confirm"


def test_changing_your_mind_before_yes_does_nothing(call):
    asked = call.ask(BOTH)
    reply = call.withdraw(asked)
    assert "haven't done anything" in reply.text
    call.confirm(asked)
    assert call.did() == []


def test_changing_your_mind_halfway_tells_the_truth(call):
    asked = call.ask(BOTH)
    call.gateway.before_act = lambda tool: call.store.withdraw(asked.request_id)
    reply = call.confirm(asked)
    assert call.did() == ["cancel_card"]
    assert reply.claims == {"cancel_card": "done", "issue_replacement": "withdrawn"}


def test_changing_your_mind_afterwards_says_it_is_already_done(call):
    asked = call.ask(BOTH)
    call.confirm(asked)
    reply = call.withdraw(asked)
    assert reply.claims == {"cancel_card": "done", "issue_replacement": "done"}
    assert "already" in reply.text


def test_bank_refusal_is_told_as_not_done(call):
    asked = call.ask("Cancel my card.")
    call.ledger.cancel_card("card-1", "someone-else")
    reply = call.confirm(asked)
    assert reply.claims == {"cancel_card": "failed"}
    assert "couldn't" in reply.text and "already cancelled" in reply.text


def test_a_card_the_caller_does_not_own_is_never_touched(tmp_path):
    class Confused:
        async def plan(self, text, cards):
            return Plan(actions=[Action(tool="cancel_card", card_id="card-77")])
    with ActionLog(tmp_path / "log.db") as log:
        call = Call(tmp_path, log, agent=Confused())
        assert call.ask("Cancel my card.").kind == "clarify"
        assert call.did() == []


def test_small_talk_gets_a_question_not_an_action(call):
    assert call.ask("What a lovely day.").kind == "clarify"


def test_unreachable_bank_at_the_start_says_nothing_was_done(call):
    call.gateway.down = True
    reply = call.ask(BOTH)
    assert (reply.kind, call.did()) == ("unavailable", [])
    assert "Nothing has been done" in reply.text


def test_an_unsettled_request_is_never_repeated_on_a_call_back(tmp_path):
    with ActionLog(tmp_path / "log.db") as log:
        call = Call(tmp_path, log, mode="none")
        asked = call.ask("Send me a new card.")
        call.bank.fault = "after"
        assert call.confirm(asked).claims == {"issue_replacement": "unknown"}
        reply = call.ask("I need a replacement card.", call_id="call-2")
        assert (reply.kind, reply.claims) == ("outcome", {"issue_replacement": "unknown"})
        assert call.did() == ["issue_replacement"]


def test_waits_for_a_bank_that_is_restarting_before_answering(call):
    asked = call.ask("Send me a new card.")
    call.gateway.gateway.log.start(f"{asked.request_id}:0", "issue_replacement", {"card_id": "card-1"})
    call.bank.fault = "down"
    waits = []

    async def bank_comes_back(seconds):
        waits.append(seconds)
        call.bank.fault = None
    call.orch.sleep = bank_comes_back
    assert call.confirm(asked).claims == {"issue_replacement": "done"}
    assert (len(waits), call.did()) == (1, ["issue_replacement"])


def test_stops_waiting_when_the_answer_never_comes(call):
    asked = call.ask("Send me a new card.")
    call.gateway.gateway.log.start(f"{asked.request_id}:0", "issue_replacement", {"card_id": "card-1"})
    call.bank.fault = "down"
    waits = []

    async def still_down(seconds):
        waits.append(seconds)
    call.orch.sleep = still_down
    assert call.confirm(asked).claims == {"issue_replacement": "unknown"}
    assert waits == list(call.orch.PATIENCE)


def test_does_not_keep_the_caller_waiting_when_waiting_cannot_help(tmp_path):
    with ActionLog(tmp_path / "log.db") as log:
        call = Call(tmp_path, log, mode="none")
        asked = call.ask("Send me a new card.")
        call.bank.fault = "after"

        async def must_not_wait(seconds):
            raise AssertionError("waited for nothing")
        call.orch.sleep = must_not_wait
        assert call.confirm(asked).claims == {"issue_replacement": "unknown"}


def test_ringing_back_does_not_wait_on_an_old_unclear_request(tmp_path):
    with ActionLog(tmp_path / "log.db") as log:
        call = Call(tmp_path, log, mode="lookup")
        asked = call.ask("Send me a new card.")
        call.bank.fault = "before"
        assert call.confirm(asked).claims == {"issue_replacement": "unknown"}

        async def must_not_wait(seconds):
            raise AssertionError("kept the caller waiting")
        call.orch.sleep = must_not_wait
        assert call.ask("I need a replacement card.", call_id="call-2").claims == {"issue_replacement": "unknown"}


def test_never_promises_a_check_it_may_not_be_able_to_make(tmp_path):
    with ActionLog(tmp_path / "log.db") as log:
        call = Call(tmp_path, log, mode="none")
        asked = call.ask("Send me a new card.")
        call.bank.fault = "after"
        assert "check" not in call.confirm(asked).text
