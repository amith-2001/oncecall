"""A whole call across three real processes."""

import threading
import time

BOTH = "Cancel my card and send a new one."


def test_a_call_with_no_trouble(world):
    w = world().start()
    asked = w.ask(BOTH)
    assert (asked["kind"], w.ledger.effects()) == ("confirm", [])
    reply = w.worker("confirm", asked["request_id"])
    assert reply["claims"] == {"cancel_card": "done", "issue_replacement": "done"}
    assert (w.count("cancel_card"), w.count("issue_replacement")) == (1, 1)


def test_worker_waits_out_a_gateway_restart(world):
    w = world().start()
    asked = w.ask(BOTH)
    w.gateway.stop()

    def back_soon():
        time.sleep(1)
        w.gateway.start()
    t = threading.Thread(target=back_soon)
    t.start()
    reply = w.worker("confirm", asked["request_id"])
    t.join()
    assert set(reply["claims"].values()) == {"done"}
    assert w.count("issue_replacement") == 1


def test_killed_between_the_two_actions_then_resumed(world):
    w = world().start()
    asked = w.ask(BOTH)
    assert w.worker("confirm", asked["request_id"], crash_at="orch.after_action_0") is None
    assert (w.count("cancel_card"), w.count("issue_replacement")) == (1, 0)
    [reply] = w.worker("resume")
    assert set(reply["claims"].values()) == {"done"}
    assert (w.count("cancel_card"), w.count("issue_replacement")) == (1, 1)
