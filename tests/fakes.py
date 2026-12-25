"""The real parts, wired together without the network."""

import asyncio

from oncecall.bank.ledger import BankRefusal
from oncecall.gateway.core import BankSaidNo, NoAnswer
from oncecall.orchestrator.workflow import GatewayDown


class DirectBank:
    """The real ledger without the network. `fault` breaks the next call at a chosen moment."""

    def __init__(self, ledger):
        self.ledger = ledger
        self.fault = None
        self.sent = 0

    async def act(self, tool, args, key):
        self.sent += 1
        fault, self.fault = self.fault, None
        if fault == "before":
            raise NoAnswer("connection lost")
        await asyncio.sleep(0.01)
        try:
            result = getattr(self.ledger, tool)(args["card_id"], key)
        except BankRefusal as e:
            raise BankSaidNo(str(e)) from e
        if fault == "after":
            raise NoAnswer("connection lost")
        return result

    async def find(self, key):
        if self.fault == "down":
            raise NoAnswer("bank is down")
        return self.ledger.find_action(key)


class DirectGateway:
    """The real gateway logic without the network. `down` makes it unreachable."""

    def __init__(self, gateway, ledger):
        self.gateway = gateway
        self.ledger = ledger
        self.down = False
        self.before_act = None

    async def cards(self, customer_id):
        if self.down:
            raise GatewayDown("gateway is down")
        return self.ledger.cards(customer_id)

    async def act(self, tool, args, key):
        if self.before_act:
            self.before_act(tool)
        if self.down:
            raise GatewayDown("gateway is down")
        return await self.gateway.call(tool, args, key)
