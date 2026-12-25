import asyncio

import pytest
from mcp import Client
from procs import Proc

from oncecall.bank.ledger import Ledger


class World:
    """A real bank process and a real gateway process, both killable."""

    def __init__(self, tmp, mode):
        self.tmp = tmp
        self.bank = Proc("oncecall.bank.server", "--db", str(tmp / "bank.db"), "--mode", mode,
                         log=tmp / "bank.log")
        self.gateway = Proc("oncecall.gateway.server", "--log", str(tmp / "log.db"), "--bank", self.bank.url,
                            "--mode", mode, "--read-only", "get_cards", log=tmp / "gateway.log")

    def start(self, bank_crash="", gateway_crash=""):
        self.bank.start(bank_crash)
        self.gateway.start(gateway_crash)
        return self

    def stop(self):
        self.gateway.stop()
        self.bank.stop()

    @property
    def ledger(self):
        return Ledger(self.tmp / "bank.db")

    def count(self, tool):
        return sum(e["tool"] == tool for e in self.ledger.effects())

    def call(self, tool, args, key=None):
        async def go():
            async with Client(self.gateway.url) as c:
                meta = {"oncecall/key": key} if key else None
                return await c.call_tool(tool, args, read_timeout_seconds=15, meta=meta)
        return asyncio.run(go())

    def tools(self):
        async def go():
            async with Client(self.gateway.url) as c:
                return {t.name: t for t in (await c.list_tools()).tools}
        return asyncio.run(go())


@pytest.fixture
def world(tmp_path):
    made = []

    def make(mode="native_key"):
        made.append(World(tmp_path, mode))
        return made[-1]
    yield make
    for w in made:
        w.stop()
