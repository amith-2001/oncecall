"""The whole system as real processes, spoken to over the same socket the page uses."""

import asyncio
import json
import uuid

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from oncecall.bank.ledger import Ledger
from oncecall.procs import answers
from oncecall.system import System, set_aside

BOTH = "Cancel my card and send a new one."


@pytest.fixture
def line(tmp_path):
    from oncecall.procs import free_port

    while True:
        port = free_port()
        if not answers(port + 1) and not answers(port + 2):
            break
    system = System(tmp_path / "data", port, model="keywords")
    system.start()
    yield system
    system.stop()


class Caller:
    def __init__(self, system):
        self.system = system
        self.call_id = uuid.uuid4().hex
        self.said = []

    async def dial(self, rejoined=False):
        for _ in range(100):
            try:
                self.ws = await connect(self.system.url.replace("http", "ws") + "/call", origin=self.system.url)
                break
            except (OSError, ConnectionClosed, InvalidStatus):
                await asyncio.sleep(0.1)
        await self.send(type="call", call_id=self.call_id, rejoined=rejoined)

    async def send(self, **m):
        await self.ws.send(json.dumps(m))

    async def until(self, words, timeout=30):
        """Listen, hearing every sentence out, until one contains these words."""
        async with asyncio.timeout(timeout):
            while True:
                m = json.loads(await self.ws.recv())
                if m["type"] == "say":
                    self.said.append(m["text"])
                    await self.send(type="spoken", id=m["id"], finished=True)
                    if words in m["text"]:
                        return m["text"]

    async def says(self, text):
        await self.send(type="heard", text=text)


def did(system):
    return [e["tool"] for e in Ledger(system.data / "bank.db").effects()]


async def supervise(system):
    while True:
        await asyncio.to_thread(system.check)
        await asyncio.sleep(0.05)


@pytest.mark.parametrize("what", ["gateway", "bank", "agent"])
def test_killed_in_the_middle_of_a_call(line, what):
    async def go():
        watching = asyncio.create_task(supervise(line))
        c = Caller(line)
        await c.dial()
        await c.until("How can I help")
        await c.send(type="crash", what=what)
        await c.says(BOTH)
        await c.until("Is that right?")
        await c.says("yes")
        try:
            await c.until("5002")
        except ConnectionClosed:
            assert what == "agent"
            await c.dial(rejoined=True)
            assert "lost you" in await c.until("5002")
        watching.cancel()
    asyncio.run(go())
    assert did(line) == ["cancel_card", "issue_replacement"]
    events = [json.loads(e) for e in (line.data / "events.jsonl").read_text().splitlines()]
    assert [(e["part"], e["what"]) for e in events] == [(what, "died"), (what, "restarted")]


def test_the_line_drops_and_the_caller_rings_back(line):
    async def go():
        c = Caller(line)
        await c.dial()
        await c.says(BOTH)
        await c.until("Is that right?")
        await c.says("yes")
        await c.until("one moment")
        await c.ws.close()
        again = Caller(line)
        await again.dial()
        assert "Welcome back" in await again.until("5002")
        await again.says("I need a replacement card")
        await again.until("already sent")
    asyncio.run(go())
    assert did(line) == ["cancel_card", "issue_replacement"]


def test_other_websites_cannot_use_the_line(line):
    async def go(origin):
        async with connect(line.url.replace("http", "ws") + "/call", origin=origin) as ws:
            await ws.recv()
    for origin in ("https://evil.example", None):
        with pytest.raises((InvalidStatus, ConnectionClosed)):
            asyncio.run(go(origin))


def test_fresh_keeps_the_old_records(tmp_path):
    data = tmp_path / "data"
    assert set_aside(data) is None
    data.mkdir()
    (data / "bank.db").write_text("old")
    assert (set_aside(data) / "bank.db").read_text() == "old"
    assert not data.exists()
