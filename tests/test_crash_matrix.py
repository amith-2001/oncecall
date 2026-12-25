"""Kill a real process at every named point, on either action, whatever the bank supports.

Then restart it, let the call finish, and have the caller ring back in different words.
"""

import pytest

BOTH = "Cancel my card and send a new one."
TOOLS = ("cancel_card", "issue_replacement")
MODES = ("native_key", "lookup", "none")
SERVER_POINTS = [
    f"{p}#{visit}"
    for p in ("gateway.before_started", "gateway.after_started", "gateway.after_bank", "gateway.after_done",
              "bank.before_commit", "bank.after_commit")
    for visit in (1, 2)
]
WORKER_POINTS = ["orch.after_confirm", "orch.before_action_0", "orch.after_action_0",
                 "orch.before_action_1", "orch.after_action_1", "orch.before_reply"]


def assert_honest(reply, world):
    """Whatever the caller was told must agree with the bank's own ledger."""
    for tool, state in reply["claims"].items():
        happened = world.count(tool)
        assert not (state == "done" and happened == 0), f"said {tool} was done, but it wasn't"
        assert not (state in ("failed", "withdrawn") and happened), f"said {tool} wasn't done, but it was"


def finish(w, mode):
    """Recover, ring back, and check every promise."""
    for reply in w.resume_here():
        assert_honest(reply, w)
    back = w.ask_here("Hello, I need a replacement card please.", call_id="call-2")
    assert back["kind"] in ("already", "outcome")
    assert_honest(back, w)
    counts = {tool: w.count(tool) for tool in TOOLS}
    assert all(n <= 1 for n in counts.values()), f"acted twice: {counts}"
    if mode == "native_key":
        assert counts == {"cancel_card": 1, "issue_replacement": 1}
        assert back["claims"] == {"issue_replacement": "done"}


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("point", SERVER_POINTS)
def test_server_killed(world, mode, point):
    side = point.split(".")[0]
    w = world(mode).start(**{f"{side}_crash": point})
    asked = w.ask_here(BOTH)
    caller = w.spawn("confirm", asked["request_id"])
    server = getattr(w, side)
    assert server.died(20), f"{point} was never reached"
    server.start()
    assert_honest(w.reply(caller), w)
    finish(w, mode)


@pytest.mark.parametrize("point", WORKER_POINTS)
def test_worker_killed(world, point):
    w = world().start()
    asked = w.ask_here(BOTH)
    assert w.worker("confirm", asked["request_id"], crash_at=point) is None, f"{point} was never reached"
    finish(w, "native_key")


def test_worker_killed_before_the_caller_said_yes(world):
    w = world().start()
    assert w.ask(BOTH, crash_at="orch.after_plan") is None
    assert w.resume_here() == []
    assert w.ledger.effects() == []
    assert w.ask_here("I need a replacement card.", call_id="call-2")["kind"] == "confirm"


def test_two_workers_confirm_the_same_request_at_once(world):
    w = world("none").start()
    asked = w.ask_here(BOTH)
    both = [w.spawn("confirm", asked["request_id"]) for _ in range(2)]
    for p in both:
        assert_honest(w.reply(p), w)
    assert [w.count(t) for t in TOOLS] == [1, 1]
