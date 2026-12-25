import asyncio
import socket

import pytest
from mcp import Client

from oncecall.bank.ledger import Ledger
from oncecall.bench.procs import Proc


@pytest.fixture
def bank(tmp_path):
    p = Proc("oncecall.bank.server", "--db", str(tmp_path / "bank.db"), log=tmp_path / "bank.log")
    yield p
    p.stop()


async def call(url, tool, **args):
    async with Client(url) as c:
        return await c.call_tool(tool, args, read_timeout_seconds=5)


def test_tools_reach_the_ledger(bank, tmp_path):
    bank.start()
    out = asyncio.run(call(bank.url, "issue_replacement", card_id="card-1", key="k1"))
    assert out.structured_content["last4"] == "5002"
    assert len(Ledger(tmp_path / "bank.db").effects()) == 1


def test_a_refusal_is_a_tool_error_with_the_reason(bank):
    bank.start()
    out = asyncio.run(call(bank.url, "cancel_card", card_id="card-99", key="k1"))
    assert out.is_error and "no such card" in out.content[0].text


@pytest.mark.parametrize("point, effects", [("bank.before_commit", 0), ("bank.after_commit", 1)])
def test_crash_points_sit_either_side_of_the_commit(bank, tmp_path, point, effects):
    bank.start(crash_at=point)
    with pytest.raises(BaseException):
        asyncio.run(call(bank.url, "issue_replacement", card_id="card-1", key="k1"))
    assert bank.died()
    assert len(Ledger(tmp_path / "bank.db").effects()) == effects


def test_stopping_the_process_really_stops_the_server(bank):
    bank.start()
    bank.stop()
    with socket.socket() as s:
        s.settimeout(0.3)
        assert s.connect_ex(("127.0.0.1", bank.port)) != 0


def test_only_a_refusal_carries_the_refused_marker(bank):
    bank.start()
    refused = asyncio.run(call(bank.url, "cancel_card", card_id="card-99", key="k1"))
    malformed = asyncio.run(call(bank.url, "cancel_card", wrong="x"))
    assert "REFUSED: " in refused.content[0].text
    assert malformed.is_error and "REFUSED: " not in malformed.content[0].text
