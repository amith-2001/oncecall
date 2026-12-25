import asyncio

import pytest

from oncecall.bench.procs import Proc
from oncecall.orchestrator.http_gateway import HttpGateway, WrongServer


def test_never_sends_an_action_to_a_server_that_is_not_the_gateway(world):
    """Pointed at the bank by mistake, every "safe" retry would act again."""
    w = world()
    w.bank.start()
    with pytest.raises(WrongServer, match="fake-bank"):
        asyncio.run(HttpGateway(w.bank.url).act("issue_replacement", {"card_id": "card-1"}, "k1"))
    assert w.ledger.effects() == []


def test_processes_never_share_a_port(tmp_path):
    ports = [Proc("any.module", log=tmp_path / "x.log").port for _ in range(300)]
    assert len(set(ports)) == 300


def test_refuses_to_start_on_a_port_somebody_else_is_using(world, tmp_path):
    w = world()
    w.bank.start()
    other = Proc("oncecall.bank.server", "--db", str(tmp_path / "other.db"), log=tmp_path / "other.log")
    other.port = w.bank.port
    with pytest.raises(RuntimeError, match="already in use"):
        other.start()
