"""The phone line: a page on this computer that hears the caller, and one conversation per call.

The browser turns speech into text and text into speech. Everything else happens here.
"""

import argparse
import asyncio
import contextlib
import logging
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from oncecall import events
from oncecall.agents.action import ScriptedActionAgent
from oncecall.agents.claude_agent import ClaudeListener, signed_in
from oncecall.agents.listener import Listener
from oncecall.agents.scripted import ScriptedListener
from oncecall.orchestrator.http_gateway import HttpGateway
from oncecall.orchestrator.store import Store
from oncecall.orchestrator.workflow import Orchestrator
from oncecall.voice.conversation import Conversation

CUSTOMER = "cust-ana"  # a real line would check who is calling first
PAGE = Path(__file__).with_name("page.html")
CRASHES = {"gateway": "gateway.after_bank", "bank": "bank.after_commit", "agent": "orch.after_action_0"}
log = logging.getLogger(__name__)


def build(data: Path, gateway_url: str, make_listener: Callable[[], Listener], port: int) -> Starlette:
    orchestrator = Orchestrator(Store(data / "calls.db"), HttpGateway(gateway_url), ScriptedActionAgent())
    hosts = ["127.0.0.1", "localhost"]

    async def page(request):
        return FileResponse(PAGE)

    async def phone(ws: WebSocket) -> None:
        # Any website could try to open this socket, so only our own page may.
        if ws.headers.get("origin") not in [f"http://{h}:{port}" for h in hosts]:
            await ws.close(1008)
            return
        await ws.accept()
        await Phone(ws, data, orchestrator, make_listener()).run()

    @contextlib.asynccontextmanager
    async def finish_what_was_open(app):
        task = asyncio.create_task(_finish_open(orchestrator))
        yield
        task.cancel()

    return Starlette(routes=[Route("/", page), WebSocketRoute("/call", phone)], lifespan=finish_what_was_open,
                     middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=hosts)])


async def _finish_open(orchestrator: Orchestrator) -> None:
    """After a crash, don't wait for the caller to ring back."""
    try:
        await orchestrator.resume()
    except Exception:
        log.exception("could not finish open requests yet")


class Phone:
    """One browser tab. It may open and close several calls."""

    def __init__(self, ws: WebSocket, data: Path, orchestrator: Orchestrator, listener: Listener) -> None:
        self.ws = ws
        self.data = data
        self.orchestrator = orchestrator
        self.listener = listener
        self.talk: Conversation | None = None

    async def run(self) -> None:
        watching = asyncio.create_task(self._watch())
        try:
            while True:
                await self._on(await self.ws.receive_json())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            watching.cancel()
            if self.talk:
                self.talk.hang_up()
                await self.talk.settled()
            if isinstance(self.listener, ClaudeListener):
                await self.listener.close()

    async def _on(self, m: dict) -> None:
        kind = m.get("type")
        if kind == "call":
            if self.talk:
                self.talk.hang_up()
            self.talk = Conversation(str(m["call_id"]), CUSTOMER, self.orchestrator, self.listener, self._send)
            if isinstance(self.listener, ClaudeListener):
                asyncio.ensure_future(self.listener.warm())  # ready by the time we've said hello
            await self.talk.begin(rejoined=bool(m.get("rejoined")))
        elif kind == "crash" and m.get("what") in CRASHES:
            (self.data / "crash").write_text(CRASHES[m["what"]])
        elif kind == "uncrash":
            (self.data / "crash").unlink(missing_ok=True)
        elif not self.talk:
            return
        elif kind == "partial":
            await self.talk.partial(str(m["text"]))
        elif kind == "heard":
            await self.talk.heard(str(m["text"]))
        elif kind == "spoken":
            self.talk.spoken(int(m["id"]), bool(m["finished"]))
        elif kind == "hangup":
            self.talk.hang_up()
            self.talk = None

    async def _send(self, message: dict) -> None:
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):  # they hung up while we were speaking
            await self.ws.send_json(message)

    async def _watch(self) -> None:
        """Show the caller's screen what the gateway and the bank have written down."""
        last = None
        while True:
            now = await asyncio.to_thread(snapshot, self.data)
            if now != last:
                last = now
                await self._send({"type": "records", **now})
            await asyncio.sleep(0.25)


def snapshot(data: Path) -> dict:
    armed = data / "crash"
    names = {v: k for k, v in CRASHES.items()}
    try:
        waiting = names.get(armed.read_text())
    except OSError:
        waiting = None
    return {
        "log": _rows(data / "log.db", "SELECT key, tool, state, started_at, finished_at FROM actions"
                                      " ORDER BY rowid DESC LIMIT 20"),
        "effects": _rows(data / "bank.db", "SELECT id, tool, result, at FROM effects ORDER BY id DESC LIMIT 20"),
        "cards": _rows(data / "bank.db", "SELECT last4, status FROM cards ORDER BY rowid"),
        "events": events.latest(data, 8),
        "armed": waiting,
    }


def _rows(path: Path, query: str) -> list[dict]:
    if not path.exists():
        return []
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=2)
    try:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute(query)]
    except sqlite3.OperationalError:  # not created yet
        return []
    finally:
        db.close()


def _check_sign_in() -> None:
    if not signed_in():
        log.warning("Claude isn't signed in, so the agent can't understand callers. The README says how to sign in.")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1", help="where to listen (default: only this computer)")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--data", type=Path, required=True)
    p.add_argument("--gateway", required=True)
    p.add_argument("--model", default="sonnet", help='a Claude model, or "keywords" for simple rules')
    a = p.parse_args()

    def make_listener() -> Listener:
        return ScriptedListener() if a.model == "keywords" else ClaudeListener(a.model)
    if a.model != "keywords":  # on the side, so a restart in the middle of a call isn't held up
        threading.Thread(target=_check_sign_in, daemon=True).start()
    uvicorn.run(build(a.data, a.gateway, make_listener, a.port), host=a.host, port=a.port, log_level="warning",
                timeout_graceful_shutdown=3)


if __name__ == "__main__":
    main()
