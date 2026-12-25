"""One phone call: who is speaking, what is waiting for a yes, and what the caller has been told."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from oncecall.agents import voice
from oncecall.agents.action import Plan
from oncecall.agents.listener import Heard, Listener
from oncecall.orchestrator.workflow import GatewayDown, Orchestrator
from oncecall.voice.listening import is_echo, is_murmur, quick, wants_to_stop

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Line:
    """Something the agent says. `tells` are requests whose outcome it gives; `asks` is one it reads back."""

    id: int
    text: str
    tells: tuple[str, ...] = ()
    asks: str | None = None
    ends: bool = False


class Conversation:
    def __init__(self, call_id: str, customer_id: str, orchestrator: Orchestrator, listener: Listener,
                 send: Callable[[dict], Awaitable[None]], pause: float = 0.6, patience: float = 2.5) -> None:
        self.call_id = call_id
        self.customer_id = customer_id
        self.orch = orchestrator
        self.store = orchestrator.store
        self.listener = listener
        self.send = send
        self.pause = pause
        self.patience = patience

        self.waiting: str | None = None  # the request read back and not yet answered
        self.read_back_heard = False
        self.acting: asyncio.Task | None = None
        self.acting_on: str | None = None
        self.thinking: asyncio.Task | None = None
        self.unanswered = ""

        self.on_air: dict[int, Line] = {}  # sent to the phone and not finished yet
        self.last_said = ""
        self.missed: list[Line] = []
        self.sent = 0
        self.stopping = False
        self.overheard = False
        self.last_sound = 0.0
        self.over = False
        self._tasks: set[asyncio.Task] = set()

    # What the phone tells us

    async def begin(self, rejoined: bool = False) -> None:
        """Pick up the phone. Anything an earlier call left open is finished and reported first."""
        await self.orch.resume(self.customer_id)
        untold = self.store.untold(self.customer_id)
        news = " ".join(voice.outcome(self.store.actions(r)) for r in untold)
        pending = self.store.pending(self.call_id) if rejoined else None
        if pending:
            self.waiting = pending
            question = voice.read_back(self.store.actions(pending))
            await self._say(" ".join(filter(None, [voice.LOST_YOU, news, question])), tells=untold, asks=pending)
        elif rejoined:
            await self._say(f"{voice.LOST_YOU} {news + ' ' + voice.ANYTHING_ELSE if news else voice.SAY_AGAIN}",
                            tells=untold)
        elif news:
            await self._say(f"{voice.WELCOME_BACK} {news} {voice.ANYTHING_ELSE}", tells=untold)
        else:
            await self._say(voice.GREETING)

    async def partial(self, text: str) -> None:
        """The caller is making a sound. Decide at once whether to stop talking."""
        self.last_sound = time.monotonic()
        if not self.on_air:
            return
        if is_echo(text, self._saying()):
            self.overheard = True
            return
        reading_back = any(line.asks for line in self.on_air.values())
        if is_murmur(text) or (reading_back and quick(text) == "yes") or self.stopping:
            return
        self.stopping = True
        await self.send({"type": "stop"})

    async def heard(self, text: str) -> None:
        """The caller finished a phrase. If we were still thinking about the last one, it's one sentence."""
        overheard, self.overheard = self.overheard, False
        if overheard and is_echo(text, self._saying()):
            return
        if self.thinking and not self.thinking.done():
            self.thinking.cancel()
            text = f"{self.unanswered} {text}"
        self.unanswered = text
        self.thinking = self._spawn(self._answer(text))

    def spoken(self, line_id: int, finished: bool) -> None:
        """The phone finished a sentence, or was cut off in the middle of it."""
        line = self.on_air.pop(line_id, None)
        self.stopping = self.stopping and bool(self.on_air)
        if line is None:
            return
        if not finished:
            if line.tells:
                self.missed.append(line)
            return
        for request_id in line.tells:
            self.store.mark_told(request_id)
        if line.asks and line.asks == self.waiting:
            self.read_back_heard = True
        if line.ends:
            self._spawn(self.send({"type": "end"}))

    def hang_up(self) -> None:
        """Nobody is listening any more. What the caller already said still counts."""
        self.over = True

    async def settled(self) -> None:
        while running := [t for t in self._tasks if not t.done()]:
            await asyncio.wait(running)

    # What we do about it

    async def _answer(self, text: str) -> None:
        late = self._spawn(self._after(self.patience, voice.ONE_MOMENT))
        try:
            await self._respond(text)
        except GatewayDown:
            await self._say(voice.UNAVAILABLE)
        except Exception:
            log.exception("could not answer")
            await self._say(voice.TROUBLE)
        finally:
            late.cancel()

    async def _respond(self, text: str) -> None:
        busy = self.acting is not None and not self.acting.done()
        if busy and wants_to_stop(text):
            await self.orch.withdraw(self.acting_on)
            return await self._say(voice.STOPPING)
        meaning = quick(text) if self.waiting else None
        cards = []
        if meaning:
            heard = Heard(intent=meaning, actions=[], topic="other")
        else:
            cards = await self.orch.gateway.cards(self.customer_id)
            heard = await self.listener.understand(
                text, cards=cards, agent_said=self.last_said, waiting=self.waiting is not None)
        await self._quiet()  # "Yes... but not the new card"

        if heard.intent == "act" and heard.actions:
            await self._new_request(text, heard)
        elif heard.intent == "question":
            await self._say(self._fact(heard.topic, cards), again=True)
        elif heard.intent == "goodbye":
            await self._goodbye()
        elif self.waiting and heard.intent == "yes":
            await self._yes()
        elif self.waiting and heard.intent == "no":
            await self._decline()
            await self._say(voice.LEFT_ALONE)
        elif self.waiting:
            await self._say(voice.DIDNT_CATCH, again=True)
        elif not busy:
            await self._say(voice.ANYTHING_ELSE if heard.intent == "no" else voice.CLARIFY)

    async def _yes(self) -> None:
        if not self.read_back_heard:
            # Too early to be an answer. If the question was cut off, ask it again.
            if not any(line.asks == self.waiting for line in self.on_air.values()):
                await self._say("", again=True)
            return
        request_id, self.waiting = self.waiting, None
        self.acting_on = request_id
        self.acting = self._spawn(self._act(request_id))
        await self._say(voice.ON_IT)

    async def _act(self, request_id: str) -> None:
        late = self._spawn(self._after(2 * self.patience, voice.STILL_HERE))
        try:
            reply = (await self.orch.confirm(request_id)).text
        except Exception:
            log.exception("could not finish %s", request_id)
            reply = voice.outcome(self.store.actions(request_id))
        finally:
            late.cancel()
        await self._say(reply, tells=[request_id])

    async def _new_request(self, text: str, heard: Heard) -> None:
        if self.acting:
            await asyncio.wait([self.acting])
        await self._decline()
        reply = await self.orch.ask(self.call_id, self.customer_id, text, Plan(actions=heard.actions))
        asks = reply.request_id if reply.request_id and self.store.actions(reply.request_id) else None
        self.waiting, self.read_back_heard = asks, False
        await self._say(reply.text, asks=asks)

    async def _decline(self) -> None:
        if self.waiting:
            request_id, self.waiting = self.waiting, None
            await self.orch.withdraw(request_id)

    async def _goodbye(self) -> None:
        await self._decline()
        if self.acting:
            await asyncio.wait([self.acting])
        await self._say(voice.GOODBYE, ends=True)

    def _fact(self, topic: str, cards: list[dict]) -> str:
        if topic == "cards":
            return voice.cards(cards)
        if topic == "done_so_far":
            done = self.store.recent(self.customer_id, self.orch.now() - 24 * 3600)
            return voice.outcome(done) if done else voice.NOTHING_YET
        if topic in ("abilities", "delivery"):
            return voice.ABILITIES if topic == "abilities" else voice.DELIVERY
        answer = voice.NO_PERSON if topic == "person" else voice.CANT_HELP
        return answer if self.waiting else f"{answer} {voice.ABILITIES}"

    async def _after(self, seconds: float, text: str) -> None:
        await asyncio.sleep(seconds)
        await self._quiet()
        await self._say(text, keep_missed=True)

    async def _quiet(self) -> None:
        while time.monotonic() - self.last_sound < self.pause:
            await asyncio.sleep(self.pause / 4)

    async def _say(self, text: str, *, tells=(), asks: str | None = None, ends: bool = False,
                   again: bool = False, keep_missed: bool = False) -> None:
        """`again` repeats the question the caller still has to answer."""
        if self.over:
            return
        if self.missed and not keep_missed:
            news = " ".join(line.text for line in self.missed)
            if not tells:
                text = f"{text} {voice.MISSED} {news}"
            tells = [*tells, *(r for line in self.missed for r in line.tells)]
            self.missed = []
        if again and self.waiting:
            asks = self.waiting
            text = f"{text} {voice.read_back(self.store.actions(asks))}"
        self.sent += 1
        line = Line(self.sent, text.strip(), tuple(tells), asks, ends)
        self.on_air[line.id] = line
        self.last_said = line.text
        await self.send({"type": "say", "id": line.id, "text": line.text})

    def _saying(self) -> str:
        return " ".join(line.text for line in self.on_air.values()) or self.last_said

    def _spawn(self, work: Awaitable) -> asyncio.Task:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task
