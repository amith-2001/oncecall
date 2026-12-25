"""Whole calls, with the caller interrupting, hanging up and ringing back. The bank's ledger is the judge."""

import asyncio

import pytest
from test_workflow import ANA, Call

from oncecall.agents.scripted import ScriptedListener
from oncecall.gateway.log import ActionLog
from oncecall.voice.conversation import Conversation

BOTH = "Cancel my card and send a new one."


class Phone:
    """The caller's end of the line. By default they hear every sentence to the end."""

    def __init__(self, bank, call_id="call-1", listener=None):
        self.said = []
        self.stops = 0
        self.ended = False
        self.hears_it_all = True
        self.talk = Conversation(call_id, ANA, bank.orch, listener or ScriptedListener(), self.receive, pause=0)

    async def receive(self, message):
        if message["type"] == "say":
            self.said.append(message)
            if self.hears_it_all:
                self.talk.spoken(message["id"], finished=True)
        elif message["type"] == "stop":
            self.stops += 1
        elif message["type"] == "end":
            self.ended = True

    async def says(self, text):
        self.said.clear()
        await self.talk.partial(text)
        await self.talk.heard(text)
        await self.talk.settled()
        return self.heard

    @property
    def heard(self):
        return " ".join(m["text"] for m in self.said)


@pytest.fixture
def bank(tmp_path):
    with ActionLog(tmp_path / "log.db") as log:
        yield Call(tmp_path, log)


def test_a_whole_call(bank):
    async def go():
        p = Phone(bank)
        await p.talk.begin()
        assert "How can I help" in p.heard
        assert "Is that right?" in await p.says(BOTH)
        assert bank.did() == []
        assert "5002" in await p.says("yes")
        await p.says("bye")
        assert p.ended
    asyncio.run(go())
    assert bank.did() == ["cancel_card", "issue_replacement"]


def test_no_means_nothing_happens(bank):
    async def go():
        p = Phone(bank)
        await p.says(BOTH)
        assert "leave it" in await p.says("no")
        await p.says("yes")
    asyncio.run(go())
    assert bank.did() == []


def test_changing_the_request_replaces_the_old_one(bank):
    async def go():
        p = Phone(bank)
        await p.says(BOTH)
        said = await p.says("Actually only send a new one")
        assert "cancel" not in said
        await p.says("yes")
    asyncio.run(go())
    assert bank.did() == ["issue_replacement"]


def test_a_question_before_yes_gets_an_answer_and_the_question_again(bank):
    async def go():
        p = Phone(bank)
        await p.says(BOTH)
        said = await p.says("which cards do I have?")
        assert "ending 1234" in said and "Is that right?" in said
        said = await p.says("wait, how long will it take?")
        assert "delivery date" in said and "Is that right?" in said
        await p.says("yes")
    asyncio.run(go())
    assert len(bank.did()) == 2


def test_yes_does_not_count_until_the_read_back_was_heard(bank):
    """Otherwise the microphone could pick up the agent's own voice and agree with it."""
    async def go():
        p = Phone(bank)
        p.hears_it_all = False
        await p.says(BOTH)
        reading = p.said[-1]["id"]
        await p.says("yes")
        assert (bank.did(), p.stops) == ([], 0)
        p.talk.spoken(reading, finished=True)
        await p.says("yes")
    asyncio.run(go())
    assert len(bank.did()) == 2


def test_its_own_voice_is_ignored(bank):
    async def go():
        p = Phone(bank)
        p.hears_it_all = False
        await p.says(BOTH)
        assert await p.says("cancel your card ending 1234") == ""
        assert p.stops == 0
    asyncio.run(go())


def test_talking_over_it_stops_it(bank):
    async def go():
        p = Phone(bank)
        p.hears_it_all = False
        await p.talk.begin()
        await p.talk.partial("hold on")
        assert p.stops == 1
    asyncio.run(go())


def test_a_sentence_with_a_pause_is_one_request(bank):
    class Slow(ScriptedListener):
        async def understand(self, text, **kw):
            await asyncio.sleep(0.05)
            return await super().understand(text, **kw)

    async def go():
        p = Phone(bank, listener=Slow())
        await p.talk.heard("Cancel my card")
        await asyncio.sleep(0.01)
        said = await p.says("and send a new one")
        assert "cancel" in said and "send you a new one" in said
        assert len(p.said) == 1
    asyncio.run(go())


def test_waits_when_the_caller_is_still_making_a_sound(bank):
    async def go():
        p = Phone(bank)
        p.talk.pause = 0.1
        await p.talk.heard("Somebody took my card")
        for _ in range(6):
            await p.talk.partial("please")
            await asyncio.sleep(0.03)
        assert p.said == []
        await p.says("please cancel it")
        assert len(p.said) == 1 and "Is that right?" in p.heard
    asyncio.run(go())


def test_stop_halfway_keeps_what_was_not_sent_from_happening(bank):
    async def go():
        p = Phone(bank)
        await p.says(BOTH)
        reached, carry_on = asyncio.Event(), asyncio.Event()
        real = bank.gateway.act

        async def held(tool, args, key):
            reached.set()
            await carry_on.wait()
            return await real(tool, args, key)
        bank.gateway.act = held
        await p.talk.heard("yes")
        await reached.wait()
        await p.talk.heard("wait, stop")
        await asyncio.sleep(0.01)
        carry_on.set()
        await p.talk.settled()
        assert "I've cancelled your card" in p.heard and "I didn't send a new card" in p.heard
    asyncio.run(go())
    assert bank.did() == ["cancel_card"]


def test_an_outcome_cut_off_by_a_question_is_said_again(bank):
    async def go():
        p = Phone(bank)
        await p.says(BOTH)
        p.hears_it_all = False
        await p.says("yes")
        for m in list(p.said):
            p.talk.spoken(m["id"], finished=False)
        p.hears_it_all = True
        assert "5002" in await p.says("what can you do?")
        assert "5002" not in await p.says("what can you do?")
    asyncio.run(go())


def test_hanging_up_midway_then_ringing_back(bank):
    """The first thing they hear is what happened to the request they never got an answer to."""
    async def go():
        p = Phone(bank)
        await p.says(BOTH)
        p.hears_it_all = False
        await p.talk.heard("yes")
        p.talk.hang_up()
        await p.talk.settled()
        assert len(bank.did()) == 2
        again = Phone(bank, "call-2")
        await again.talk.begin()
        assert "cut off" in again.heard and "5002" in again.heard
        assert "already sent" in await again.says("I need a replacement card")
        await again.says("no")
        third = Phone(bank, "call-3")
        await third.talk.begin()
        assert "5002" not in third.heard
    asyncio.run(go())
    assert bank.did() == ["cancel_card", "issue_replacement"]


def test_the_agent_crashes_and_the_same_call_carries_on(bank):
    async def go():
        p = Phone(bank)
        await p.says(BOTH)
        request = p.talk.waiting
        bank.restart()
        after = Phone(bank)
        await after.talk.begin(rejoined=True)
        assert after.talk.waiting == request and "Is that right?" in after.heard
        await after.says("yes")
    asyncio.run(go())
    assert bank.did() == ["cancel_card", "issue_replacement"]


def test_an_unconfirmed_request_does_not_carry_over_to_a_new_call(bank):
    async def go():
        await Phone(bank).says(BOTH)
        again = Phone(bank, "call-2")
        await again.talk.begin()
        await again.says("yes")
    asyncio.run(go())
    assert bank.did() == []


def test_when_the_model_is_down_it_says_so_and_does_nothing(bank):
    class Down:
        async def understand(self, text, **kw):
            raise RuntimeError("no model")

    async def go():
        assert "Nothing has been done" in await Phone(bank, listener=Down()).says(BOTH)
    asyncio.run(go())
    assert bank.did() == []
