"""A whole system of real processes on this machine: bank, gateway and call workers."""

import asyncio
import json
import os
import subprocess
from dataclasses import asdict

from mcp import Client

from oncecall.agents.action import ScriptedActionAgent
from oncecall.bank.ledger import Ledger
from oncecall.bench.procs import Proc, python_command
from oncecall.orchestrator.http_gateway import HttpGateway
from oncecall.orchestrator.store import Store
from oncecall.orchestrator.workflow import Orchestrator

CUSTOMER = "cust-ana"


class World:
    """A real bank process and a real gateway process, both killable."""

    def __init__(self, tmp, mode):
        self.tmp = tmp
        self.bank = Proc("oncecall.bank.server", "--db", str(tmp / "bank.db"), "--mode", mode,
                         log=tmp / "bank.log")
        self.gateway = Proc("oncecall.gateway.server", "--log", str(tmp / "log.db"), "--bank", self.bank.url,
                            "--mode", mode, "--read-only", "get_cards", log=tmp / "gateway.log")

    def start(self, bank_crash="", gateway_crash=""):
        self.bank.launch(bank_crash)
        self.gateway.launch(gateway_crash)
        self.bank.ready()
        self.gateway.ready()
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

    def spawn(self, *args, crash_at="", module="oncecall.orchestrator.worker", server=None):
        """Start one step of a call in its own process, without waiting for it."""
        python, env = python_command()
        return subprocess.Popen(
            [python, "-m", module, "--store", str(self.tmp / "calls.db"), "--gateway", (server or self.gateway).url, *args],
            env={**os.environ, **env, "ONCECALL_CRASH_AT": crash_at},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    @staticmethod
    def reply(proc, may_crash=False):
        """What the step answered, or None if it was killed."""
        out, err = proc.communicate(timeout=60)
        if may_crash and proc.returncode != 0 and "Traceback" not in err:
            return None
        if proc.returncode != 0:
            raise RuntimeError(err[-3000:])
        return json.loads(out)

    def worker(self, *args, crash_at="", **kw):
        return self.reply(self.spawn(*args, crash_at=crash_at, **kw), may_crash=bool(crash_at))

    def ask(self, text, call_id="call-1", **kw):
        return self.worker("ask", "--call", call_id, "--customer", CUSTOMER, text, **kw)

    def _fresh_orchestrator(self):
        return Orchestrator(Store(self.tmp / "calls.db"), HttpGateway(self.gateway.url), ScriptedActionAgent())

    def ask_here(self, text, call_id="call-1"):
        """Same as `ask`, but inside this process. For steps that nothing is going to kill."""
        return asdict(asyncio.run(self._fresh_orchestrator().ask(call_id, CUSTOMER, text)))

    def resume_here(self):
        return [asdict(r) for r in asyncio.run(self._fresh_orchestrator().resume())]

    def tools(self):
        async def go():
            async with Client(self.gateway.url) as c:
                return {t.name: t for t in (await c.list_tools()).tools}
        return asyncio.run(go())
