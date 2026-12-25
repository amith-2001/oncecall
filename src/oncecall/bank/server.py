"""The bank's tools as an MCP server."""

import argparse
import asyncio
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from oncecall import failpoints
from oncecall.bank.ledger import BankRefusal, Ledger


def build(ledger: Ledger) -> MCPServer:
    server = MCPServer("fake-bank", log_level="WARNING")

    def act(method, card_id: str, key: str | None) -> dict[str, Any]:
        failpoints.hit("bank.before_commit")
        try:
            result = method(card_id, key)
        except BankRefusal as e:
            raise ToolError(f"REFUSED: {e}") from e
        failpoints.hit("bank.after_commit")
        return result

    @server.tool()
    def get_cards(customer_id: str) -> dict[str, Any]:
        """List a customer's cards. Changes nothing."""
        return {"cards": ledger.cards(customer_id)}

    @server.tool()
    def cancel_card(card_id: str, key: str | None = None) -> dict[str, Any]:
        """Cancel a card for good."""
        return act(ledger.cancel_card, card_id, key)

    @server.tool()
    def issue_replacement(card_id: str, key: str | None = None) -> dict[str, Any]:
        """Issue and post a new card on the same account."""
        return act(ledger.issue_replacement, card_id, key)

    @server.tool()
    def find_action(key: str) -> dict[str, Any]:
        """Say whether an action with this key took effect. Changes nothing."""
        return ledger.find_action(key)

    return server


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1", help="where to listen (default: only this computer)")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--db", required=True)
    p.add_argument("--mode", choices=["native_key", "lookup", "none"], default="native_key")
    a = p.parse_args()
    server = build(Ledger(a.db, a.mode))
    asyncio.run(server.run_streamable_http_async(host=a.host, port=a.port, stateless_http=True, json_response=True))


if __name__ == "__main__":
    main()
