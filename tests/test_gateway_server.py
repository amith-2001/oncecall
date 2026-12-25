"""The gateway as a real process, talking MCP on both sides."""

import pytest

CARD = {"card_id": "card-1"}


def status(result):
    return result.meta["oncecall/status"]


def test_tools_pass_through_without_exposing_the_key(world):
    tools = world().start().tools()
    assert {"get_cards", "cancel_card", "issue_replacement"} <= set(tools)
    assert "key" not in tools["cancel_card"].input_schema["properties"]
    assert "find_action" not in tools


def test_reading_needs_no_key(world):
    out = world().start().call("get_cards", {"customer_id": "cust-ana"})
    assert out.structured_content["cards"][0]["last4"] == "1234"


def test_action_without_a_key_is_not_sent(world):
    w = world().start()
    out = w.call("issue_replacement", CARD)
    assert (out.is_error, status(out), w.count("issue_replacement")) == (True, "not_sent", 0)


def test_retry_gets_the_saved_result(world):
    w = world().start()
    first = w.call("issue_replacement", CARD, "k1")
    again = w.call("issue_replacement", CARD, "k1")
    assert first.structured_content == again.structured_content
    assert (status(again), again.meta["oncecall/replayed"]) == ("done", True)
    assert w.count("issue_replacement") == 1


def test_bank_refusal_reaches_the_caller(world):
    w = world().start()
    w.call("cancel_card", CARD, "k1")
    out = w.call("cancel_card", CARD, "k2")
    assert (out.is_error, status(out)) == (True, "failed")
    assert "already cancelled" in out.content[0].text


@pytest.mark.parametrize("mode, expected", [("native_key", "done"), ("lookup", "done"), ("none", "unknown")])
@pytest.mark.parametrize("point", ["gateway.after_bank"])
def test_gateway_killed_after_the_bank_acted(world, mode, expected, point):
    w = world(mode).start(gateway_crash=point)
    with pytest.raises(BaseException):
        w.call("issue_replacement", CARD, "k1")
    assert w.gateway.died()
    w.gateway.start()
    assert status(w.call("issue_replacement", CARD, "k1")) == expected
    assert w.count("issue_replacement") == 1


def test_bank_killed_after_acting_is_unknown_until_it_returns(world):
    w = world().start(bank_crash="bank.after_commit")
    assert status(w.call("issue_replacement", CARD, "k1")) == "unknown"
    assert w.bank.died()
    w.bank.start()
    assert status(w.call("issue_replacement", CARD, "k1")) == "done"
    assert w.count("issue_replacement") == 1
