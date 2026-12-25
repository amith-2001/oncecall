import pytest

from oncecall.bank.ledger import BankRefusal, Ledger


@pytest.fixture
def make(tmp_path):
    def _make(mode="native_key"):
        return Ledger(tmp_path / f"{mode}.db", mode)
    return _make


def count(ledger, tool):
    return sum(e["tool"] == tool for e in ledger.effects())


def test_new_bank_has_one_active_card_for_the_sample_customer(make):
    cards = make().cards("cust-ana")
    assert [(c["last4"], c["status"]) for c in cards] == [("1234", "active")]


def test_same_key_issues_one_card_and_returns_the_same_result(make):
    ledger = make()
    first = ledger.issue_replacement("card-1", "k1")
    assert ledger.issue_replacement("card-1", "k1") == first
    assert count(ledger, "issue_replacement") == 1


def test_without_a_key_a_repeat_issues_a_second_card(make):
    ledger = make()
    ledger.issue_replacement("card-1", None)
    ledger.issue_replacement("card-1", None)
    assert count(ledger, "issue_replacement") == 2


def test_lookup_mode_records_the_key_but_does_not_dedupe(make):
    ledger = make("lookup")
    ledger.issue_replacement("card-1", "k1")
    ledger.issue_replacement("card-1", "k1")
    assert count(ledger, "issue_replacement") == 2
    assert ledger.find_action("k1")["found"] is True


def test_none_mode_cannot_answer_a_lookup(make):
    ledger = make("none")
    ledger.issue_replacement("card-1", "k1")
    assert ledger.find_action("k1") == {"supported": False, "found": False, "result": None}


def test_find_action_says_not_found_for_an_unused_key(make):
    assert make().find_action("nope") == {"supported": True, "found": False, "result": None}


def test_replacement_belongs_to_the_same_account_as_the_old_card(make):
    ledger = make()
    new = ledger.issue_replacement("card-1", "k1")
    old, replacement = ledger.cards("cust-ana")
    assert replacement["card_id"] == new["card_id"]
    assert replacement["account_id"] == old["account_id"]


def test_cancelling_a_cancelled_card_is_refused(make):
    ledger = make()
    ledger.cancel_card("card-1", "k1")
    with pytest.raises(BankRefusal, match="already cancelled"):
        ledger.cancel_card("card-1", "k2")
    assert count(ledger, "cancel_card") == 1


def test_unknown_card_is_refused(make):
    with pytest.raises(BankRefusal, match="no such card"):
        make().issue_replacement("card-99", "k1")


def test_ledger_survives_reopening(tmp_path):
    Ledger(tmp_path / "b.db").issue_replacement("card-1", "k1")
    assert count(Ledger(tmp_path / "b.db"), "issue_replacement") == 1


def test_reusing_a_key_for_a_different_action_is_refused(make):
    ledger = make()
    ledger.issue_replacement("card-1", "k1")
    with pytest.raises(BankRefusal, match="different action"):
        ledger.cancel_card("card-1", "k1")
