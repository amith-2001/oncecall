"""The gateway as an MCP server. Agents see the bank's tools; every action goes through the log."""

import argparse
import sqlite3

import uvicorn
from mcp.server import Server
from mcp.types import CallToolResult, ListToolsResult, TextContent

from oncecall.gateway.core import Gateway, KeyRequired, Outcome
from oncecall.gateway.http_bank import LOOKUP_TOOL, HttpBank
from oncecall.gateway.log import ActionLog, KeyConflict

GATEWAY_NAME = "oncecall-gateway"
KEY = "oncecall/key"
UNKNOWN = "Outcome unknown. The action may or may not have happened, so it was not repeated."


def build(gateway: Gateway, bank: HttpBank, read_only: set[str]) -> Server:
    """Every tool counts as an action unless it is listed as read-only."""

    async def list_tools(ctx, params) -> ListToolsResult:
        return ListToolsResult(tools=[_without_key(t) for t in await bank.tools() if t.name != LOOKUP_TOOL])

    async def call_tool(ctx, params) -> CallToolResult:
        args = params.arguments or {}
        if params.name in read_only:
            return await bank.raw(params.name, args)
        key = (params.meta or {}).get(KEY)
        try:
            return _reply(await gateway.call(params.name, args, key))
        except (KeyRequired, KeyConflict) as e:
            return _error("not_sent", str(e))
        except sqlite3.Error as e:
            return _error("unknown", f"The action log is unavailable: {e}")

    return Server(GATEWAY_NAME, on_list_tools=list_tools, on_call_tool=call_tool)


def _reply(out: Outcome) -> CallToolResult:
    if out.status == "unknown":
        return _error("unknown", UNKNOWN, may_settle=out.may_settle)
    if out.status == "failed":
        return _error("failed", out.result["reason"], out.replayed)
    return CallToolResult(
        content=[TextContent(text=str(out.result))], structured_content=out.result, _meta=_meta("done", out.replayed)
    )


def _error(status: str, text: str, replayed: bool = False, may_settle: bool = True) -> CallToolResult:
    meta = {**_meta(status, replayed), "oncecall/may-settle": may_settle}
    return CallToolResult(content=[TextContent(text=text)], is_error=True, _meta=meta)


def _meta(status: str, replayed: bool) -> dict:
    return {"oncecall/status": status, "oncecall/replayed": replayed}


def _without_key(tool):
    schema = {**tool.input_schema, "properties": {k: v for k, v in tool.input_schema["properties"].items() if k != "key"}}
    return tool.model_copy(update={"input_schema": schema})


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1", help="where to listen (default: only this computer)")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--log", required=True)
    p.add_argument("--bank", required=True, help="URL of the bank's MCP server")
    p.add_argument("--mode", choices=["native_key", "lookup", "none"], default="native_key",
                   help="what the bank supports")
    p.add_argument("--read-only", nargs="*", default=[], help="tools that change nothing")
    a = p.parse_args()
    bank = HttpBank(a.bank)
    with ActionLog(a.log) as log:
        app = build(Gateway(log, bank, a.mode), bank, set(a.read_only)).streamable_http_app(
            stateless_http=True, json_response=True, host=a.host
        )
        uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
