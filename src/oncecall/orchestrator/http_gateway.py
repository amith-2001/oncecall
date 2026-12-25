"""Talks to the gateway's MCP server, retrying with the same key until it answers."""

import asyncio

from mcp import Client
from mcp.types import CallToolResult

from oncecall.gateway.core import Outcome
from oncecall.gateway.server import KEY
from oncecall.orchestrator.workflow import GatewayDown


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
        status = (out.meta or {}).get("oncecall/status", "unknown")
        if status == "not_sent":
            raise NotSent(text)
        result = {"done": out.structured_content, "failed": {"reason": text}}.get(status)
        return Outcome(status, result, (out.meta or {}).get("oncecall/replayed", False))

    async def _call(self, tool: str, args: dict, meta: dict | None) -> CallToolResult:
        """Safe to repeat: reads change nothing, and actions carry the same key each time."""
        for attempt in range(self.attempts):
            if attempt:
                await asyncio.sleep(0.2 * 2**attempt)
            try:
                async with Client(self.url) as c:
                    return await c.call_tool(tool, args, read_timeout_seconds=self.timeout, meta=meta)
            except Exception as e:  # every transport failure looks the same from here
                last = e
        raise GatewayDown(f"{tool}: {type(last).__name__}") from last
