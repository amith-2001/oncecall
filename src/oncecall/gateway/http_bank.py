"""Talks to the bank's MCP server and sorts its answers into yes, no and unclear."""

from mcp import Client
from mcp.types import CallToolResult

from oncecall.gateway.core import BankSaidNo, NoAnswer

LOOKUP_TOOL = "find_action"
REFUSED = "REFUSED: "


class HttpBank:
    def __init__(self, url: str, timeout: float = 5) -> None:
        self.url = url
        self.timeout = timeout

    async def raw(self, tool: str, args: dict) -> CallToolResult:
        async with Client(self.url) as c:
            return await c.call_tool(tool, args, read_timeout_seconds=self.timeout)

    async def tools(self) -> list:
        async with Client(self.url) as c:
            return (await c.list_tools()).tools

    async def act(self, tool: str, args: dict, key: str) -> dict:
        return await self._ask(tool, {**args, "key": key})

    async def find(self, key: str) -> dict:
        return await self._ask(LOOKUP_TOOL, {"key": key})

    async def _ask(self, tool: str, args: dict) -> dict:
        try:
            out = await self.raw(tool, args)
        except Exception as e:  # lost connection, timeout, protocol error: all equally unclear
            raise NoAnswer(f"{tool}: {type(e).__name__}") from e
        text = " ".join(getattr(c, "text", "") for c in out.content)
        if out.is_error and REFUSED in text:
            raise BankSaidNo(text.split(REFUSED, 1)[1])
        if out.is_error or not isinstance(out.structured_content, dict):
            raise NoAnswer(f"{tool}: {text[:200]}")
        return out.structured_content
