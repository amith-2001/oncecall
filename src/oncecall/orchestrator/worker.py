"""One step of a call in its own process: ask, confirm, withdraw or resume. Prints JSON."""

import argparse
import asyncio
import json
from collections.abc import Callable
from dataclasses import asdict

from oncecall.agents.action import ScriptedActionAgent
from oncecall.orchestrator.http_gateway import HttpGateway
from oncecall.orchestrator.store import Store
from oncecall.orchestrator.workflow import Orchestrator


def main(make_store: Callable[[str], Store] = Store) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--store", required=True)
    p.add_argument("--gateway", required=True)
    p.add_argument("--model", help="an OpenAI model name; without it, keyword rules are used")
    step = p.add_subparsers(dest="step", required=True)
    ask = step.add_parser("ask")
    ask.add_argument("--call", required=True)
    ask.add_argument("--customer", required=True)
    ask.add_argument("text")
    for name in ("confirm", "withdraw"):
        step.add_parser(name).add_argument("request_id")
    step.add_parser("resume")
    a = p.parse_args()

    if a.model:
        from oncecall.agents.openai_agent import OpenAIActionAgent

        agent = OpenAIActionAgent(a.model)
    else:
        agent = ScriptedActionAgent()
    calls = Orchestrator(make_store(a.store), HttpGateway(a.gateway), agent)

    async def run():
        if a.step == "ask":
            return asdict(await calls.ask(a.call, a.customer, a.text))
        if a.step == "resume":
            return [asdict(r) for r in await calls.resume()]
        return asdict(await getattr(calls, a.step)(a.request_id))

    print(json.dumps(asyncio.run(run())))


if __name__ == "__main__":
    main()
