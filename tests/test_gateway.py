"""One test per row of the retry rules, against the real ledger."""

import asyncio
import sqlite3

import pytest

from oncecall.bank.ledger import BankRefusal, Ledger
from oncecall.gateway.core import BankSaidNo, Gateway, KeyRequired, NoAnswer
from oncecall.gateway.log import ActionLog, KeyConflict

ARGS = {"card_id": "card-1"}


class DirectBank:
    """The real ledger without the network. `fault` breaks the next call at a chosen moment."""

    def __init__(self, ledger):
        self.ledger = ledger
        self.fault = None
        self.sent = 0

    async def act(self, tool, args, key):
        self.sent += 1
        fault, self.fault = self.fault, None
        if fault == "before":
            raise NoAnswer("connection lost")
        await asyncio.sleep(0.01)
        try:
            result = getattr(self.ledger, tool)(args["card_id"], key)
        except BankRefusal as e:
            raise BankSaidNo(str(e)) from e
        if fault == "after":
            raise NoAnswer("connection lost")
        return result

    async def find(self, key):
        if self.fault == "down":
            raise NoAnswer("bank is down")
        return self.ledger.find_action(key)


@pytest.fixture
def world(tmp_path):
    logs = []

    def make(mode="native_key"):
        ledger = Ledger(tmp_path / "bank.db", mode)
        bank = DirectBank(ledger)
        log = ActionLog(tmp_path / "log.db")
        logs.append(log)
        return Gateway(log, bank, mode), bank, log
    yield make
    for log in logs:
        log.close()


def issue(gateway, key="k1", tool="issue_replacement", args=ARGS):
    return asyncio.run(gateway.call(tool, args, key))


def test_first_call_acts_and_is_saved(world):
    gateway, bank, log = world()
    out = issue(gateway)
    assert (out.status, out.result["last4"], out.replayed) == ("done", "5002", False)
    assert log.get("k1").state == "done"


def test_done_is_replayed_without_calling_the_bank(world):
    gateway, bank, _ = world()
    first = issue(gateway)
    again = issue(gateway)
    assert (again.result, again.replayed, bank.sent) == (first.result, True, 1)


def test_refusal_is_saved_and_replayed(world):
    gateway, bank, log = world()
    issue(gateway, "k1", "cancel_card")
    no = issue(gateway, "k2", "cancel_card")
    again = issue(gateway, "k2", "cancel_card")
    assert no.status == again.status == "failed"
    assert "already cancelled" in again.result["reason"]
    assert bank.sent == 2


def test_answer_lost_after_the_bank_acted_is_found_not_repeated(world):
    gateway, bank, _ = world("lookup")
    bank.fault = "after"
    assert issue(gateway).status == "done"
    assert (bank.sent, len(bank.ledger.effects())) == (1, 1)


def test_started_entry_that_landed_is_settled_from_the_bank(world):
    gateway, bank, log = world("lookup")
    log.start("k1", "issue_replacement", ARGS)
    bank.ledger.issue_replacement("card-1", "k1")
    assert issue(gateway).status == "done"
    assert len(bank.ledger.effects()) == 1


def test_started_entry_that_never_landed_is_sent_again_when_the_bank_honours_keys(world):
    gateway, bank, log = world("native_key")
    log.start("k1", "issue_replacement", ARGS)
    assert issue(gateway).status == "done"
    assert len(bank.ledger.effects()) == 1


@pytest.mark.parametrize("mode", ["lookup", "none"])
def test_without_key_support_an_unclear_action_is_unknown_and_never_resent(world, mode):
    gateway, bank, log = world(mode)
    log.start("k1", "issue_replacement", ARGS)
    assert issue(gateway).status == "unknown"
    assert issue(gateway).status == "unknown"
    assert bank.sent == 0


def test_unknown_becomes_done_once_the_bank_shows_it(world):
    gateway, bank, log = world("lookup")
    log.start("k1", "issue_replacement", ARGS)
    assert issue(gateway).status == "unknown"
    bank.ledger.issue_replacement("card-1", "k1")
    assert issue(gateway).status == "done"


def test_bank_down_during_the_check_is_unknown_not_a_resend(world):
    gateway, bank, log = world("native_key")
    log.start("k1", "issue_replacement", ARGS)
    bank.fault = "down"
    assert issue(gateway).status == "unknown"
    assert bank.sent == 0


def test_no_key_is_refused(world):
    gateway, bank, _ = world()
    with pytest.raises(KeyRequired):
        issue(gateway, key=None)
    assert bank.sent == 0


def test_known_key_with_different_details_is_refused(world):
    gateway, bank, _ = world()
    issue(gateway)
    with pytest.raises(KeyConflict):
        issue(gateway, tool="cancel_card")
    assert bank.sent == 1


def test_nothing_is_sent_when_the_log_cannot_be_written(world, monkeypatch):
    gateway, bank, log = world()

    def disk_full(*_):
        raise sqlite3.OperationalError("database or disk is full")
    monkeypatch.setattr(log, "start", disk_full)
    with pytest.raises(sqlite3.OperationalError):
        issue(gateway)
    assert bank.sent == 0


@pytest.mark.parametrize("mode", ["native_key", "none"])
def test_ten_retries_at_once_send_one_action(world, mode):
    gateway, bank, _ = world(mode)

    async def together():
        return await asyncio.gather(*(gateway.call("issue_replacement", ARGS, "k1") for _ in range(10)))
    outcomes = asyncio.run(together())
    assert {o.status for o in outcomes} == {"done"}
    assert (bank.sent, len(bank.ledger.effects())) == (1, 1)
