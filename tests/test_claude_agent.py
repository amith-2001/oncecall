"""The Claude command is replaced by a small script that speaks the same protocol. No network here."""

import asyncio
import sys

import pytest

from oncecall.agents.claude_agent import ClaudeListener, ModelDown, signed_in

FAKE = '''
import json, sys
mode = sys.argv[1]
for n, line in enumerate(sys.stdin):
    said = json.loads(json.loads(line)["message"]["content"])
    print(json.dumps({"type": "system", "subtype": "init"}), flush=True)
    if mode == "dies":
        sys.exit(3)
    answer = {"intent": "act", "topic": "other", "actions": [{"tool": "cancel_card", "card_id": said["cards"][0]["card_id"]}]}
    if mode == "nonsense":
        answer = {"intent": "transfer everything"}
    if mode == "slow":
        import time; time.sleep(30)
    print(json.dumps({"type": "result", "is_error": mode == "refused", "result": "x", "structured_output": answer}), flush=True)
'''
CARDS = [{"card_id": "card-1", "customer_id": "cust-ana", "account_id": "acct-1", "last4": "1234", "status": "active"}]


def ask(tmp_path, mode, times=1, timeout=10):
    script = tmp_path / "fake.py"
    script.write_text(FAKE)

    async def go():
        agent = ClaudeListener("sonnet", command=[sys.executable, str(script), mode], timeout=timeout)
        try:
            return [await agent.understand("cancel it", cards=CARDS, agent_said="Hi", waiting=False) for _ in range(times)]
        finally:
            await agent.close()
    return asyncio.run(go())


def test_one_process_answers_every_sentence(tmp_path):
    first, second = ask(tmp_path, "ok", times=2)
    assert first.intent == second.intent == "act"
    assert first.actions[0].card_id == "card-1"


@pytest.mark.parametrize("mode", ["dies", "nonsense", "refused"])
def test_anything_but_a_proper_answer_is_a_failure(tmp_path, mode):
    with pytest.raises(ModelDown):
        ask(tmp_path, mode)


def test_gives_up_on_a_model_that_hangs(tmp_path):
    with pytest.raises(ModelDown):
        ask(tmp_path, "slow", timeout=0.5)


def test_sends_only_what_the_model_needs():
    sent = ClaudeListener.message("cancel it", CARDS, "Hi", False)
    assert "card-1" in sent and "1234" in sent
    assert "cust-ana" not in sent and "acct-1" not in sent


def test_the_command_can_use_no_tools_and_no_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("CLAUDECODE", "1")
    agent = ClaudeListener("sonnet", command=["claude"])
    assert agent.args[agent.args.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in agent.args
    assert not {"ANTHROPIC_API_KEY", "CLAUDECODE"} & set(agent.env)


@pytest.mark.parametrize("code, expected", [(0, True), (1, False)])
def test_knows_whether_claude_is_signed_in(code, expected):
    asks = f"import sys; sys.exit({code} if sys.argv[1:] == ['auth', 'status'] else 9)"
    assert signed_in([sys.executable, "-c", asks]) is expected


def test_a_missing_claude_is_not_signed_in():
    assert signed_in(["no-such-program-here"]) is False
