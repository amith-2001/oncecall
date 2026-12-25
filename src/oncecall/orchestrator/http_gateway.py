"""Talks to the gateway's MCP server, retrying with the same key until it answers."""

import asyncio

from mcp import Client
from mcp.types import CallToolResult

from oncecall.gateway.core import Outcome
from oncecall.gateway.server import GATEWAY_NAME, KEY
from oncecall.orchestrator.workflow import GatewayDown


class WrongServer(Exception):
    """The address belongs to something other than the gateway. Nothing was sent."""


class NotSent(Exception):
    """The gateway refused to send the action. This is a bug in the caller, not bad luck."""


class HttpGateway:
    def __init__(self, url: str, attempts: int = 5, timeout: float = 20) -> None:
        self.url = url
        self.attempts = attempts
        self.timeout = timeout

    async def cards(self, customer_id: str) -> list[dict]:
        out = await self._call("get_cards", {"customer_id": customer_id}, None)
        if out.is_error:
            raise GatewayDown("the bank did not answer")
        return out.structured_content["cards"]

    async def act(self, tool: str, args: dict, key: str) -> Outcome:
        out = await self._call(tool, args, {KEY: key})
        text = " ".join(getattr(c, "text", "") for c in out.content)
        meta = out.meta or {}
        status = meta.get("oncecall/status", "unknown")
        if status == "not_sent":
            raise NotSent(text)
        result = {"done": out.structured_content, "failed": {"reason": text}}.get(status)
        return Outcome(status, result, meta.get("oncecall/replayed", False), meta.get("oncecall/may-settle", True))

    async def _call(self, tool: str, args: dict, meta: dict | None) -> CallToolResult:
        """Safe to repeat: reads change nothing, and actions carry the same key each time.

        That only holds for the real gateway, so check who answered before sending anything.
        """
        wrong = None
        for attempt in range(self.attempts):
            if attempt:
                await asyncio.sleep(0.2 * 2**attempt)
            try:
                async with Client(self.url) as c:
                    if c.server_info.name != GATEWAY_NAME:
                        wrong = c.server_info.name
                        break
                    return await c.call_tool(tool, args, read_timeout_seconds=self.timeout, meta=meta)
            except Exception as e:  # every transport failure looks the same from here
                last = e
        if wrong:
            raise WrongServer(f"{self.url} is {wrong!r}, not the gateway")
        raise GatewayDown(f"{tool}: {type(last).__name__}") from last
