"""Baseline: an agent that retries when a call fails, with no key and no saved state."""

import argparse
import asyncio
import json

from oncecall import failpoints
from oncecall.agents.action import ScriptedActionAgent
from oncecall.gateway.core import BankSaidNo, NoAnswer
from oncecall.gateway.http_bank import HttpBank


async def run(url: str, customer: str, text: str) -> dict:
    bank = HttpBank(url)
    cards = (await bank._ask("get_cards", {"customer_id": customer}))["cards"]
    told = {}
    for i, action in enumerate((await ScriptedActionAgent().plan(text, cards)).actions):
        told[action.tool] = "unknown"
        for attempt in range(5):
            if attempt:
                await asyncio.sleep(0.2 * 2**attempt)
            try:
                await bank._ask(action.tool, {"card_id": action.card_id})
                told[action.tool] = "done"
                break
            except BankSaidNo:
                told[action.tool] = "failed"
                break
            except NoAnswer:
                continue
        failpoints.hit(f"orch.after_action_{i}")
    return told


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--store", help="ignored: this agent saves nothing")
    p.add_argument("--gateway", required=True, help="the bank's own URL: there is no gateway")
    p.add_argument("--customer", default="cust-ana")
    p.add_argument("text")
    a = p.parse_args()
    print(json.dumps(asyncio.run(run(a.gateway, a.customer, a.text))))


if __name__ == "__main__":
    main()
