"""Count new cards in the bank's ledger for three designs under the same faults.

Run: python -m oncecall.bench.compare
"""

import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from oncecall.bench.world import World

FIRST = "Cancel my card and send a new one."
AGAIN = "Hello, I need a replacement card please."
SECOND = "Please send me another card as well."
ARMS = {"Retry only": "oncecall.bench.retry_only",
        "Key per call and step": "oncecall.bench.per_call",
        "Key per request": "oncecall.orchestrator.worker"}
# name, correct number of new cards, options
SCENARIOS = [
    ("Nothing goes wrong", 1, {}),
    ("Bank crashes before issuing", 1, {"bank": "bank.before_commit#2"}),
    ("Bank crashes after issuing", 1, {"bank": "bank.after_commit#2"}),
    ("Call worker crashes after issuing", 1, {"worker": "orch.after_action_1"}),
    ("Call worker is started twice", 1, {"twice": True}),
    ("Line drops, caller rings back, reworded", 1, {"then": (AGAIN, False)}),
    ("Caller really wants a second card", 2, {"then": (SECOND, True)}),
]


class Arm:
    """One design in one fresh world. The caller behaves the same way in every arm."""

    def __init__(self, world: World, module: str) -> None:
        self.w = world
        self.module = module
        self.simple = module.endswith("retry_only")

    def spawn(self, *args, crash_at=""):
        if self.simple:
            return self.w.spawn(*args, crash_at=crash_at, module=self.module, server=self.w.bank)
        return self.w.spawn(*args, crash_at=crash_at, module=self.module)

    def ask(self, text: str, call_id: str) -> dict:
        return self.w.reply(self.spawn("ask", "--call", call_id, "--customer", "cust-ana", text))

    def first_call(self, bank="", worker="", twice=False) -> None:
        step = [FIRST] if self.simple else ["confirm", self.ask(FIRST, "call-1")["request_id"]]
        procs = [self.spawn(*step, crash_at=worker) for _ in range(2 if twice else 1)]
        if bank:
            if not self.w.bank.died(20):
                raise RuntimeError(f"{bank} was never reached")
            self.w.bank.start()
        replies = [self.w.reply(p, may_crash=bool(worker)) for p in procs]
        if worker:
            if replies != [None]:
                raise RuntimeError(f"{worker} was never reached")
            self.w.reply(self.spawn(*(step if self.simple else ["resume"])))

    def next_call(self, text: str, wants_another: bool) -> None:
        """Asked "do you want another one?", the caller says what they want. Otherwise they say yes."""
        if self.simple:
            self.w.reply(self.spawn(text))
            return
        reply = self.ask(text, "call-2")
        if reply["kind"] == "confirm" or wants_another:
            self.w.reply(self.spawn("confirm", reply["request_id"]))


def run(job) -> dict:
    (name, correct, options), (arm, module) = job
    options = dict(options)
    then = options.pop("then", None)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        w = World(Path(tmp), "native_key")
        try:
            w.start(bank_crash=options.get("bank", ""))
            a = Arm(w, module)
            a.first_call(**options)
            if then:
                a.next_call(*then)
            return {"scenario": name, "arm": arm, "correct": correct, "new_cards": w.count("issue_replacement")}
        finally:
            w.stop()


def main() -> None:
    jobs = [(s, a) for s in SCENARIOS for a in ARMS.items()]
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(run, jobs))
    got = {(r["scenario"], r["arm"]): r["new_cards"] for r in rows}
    print("| New cards issued | Correct | " + " | ".join(ARMS) + " |")
    print("|---|---|" + "---|" * len(ARMS))
    for name, correct, _ in SCENARIOS:
        cells = [str(n) if n == correct else f"**{n}**" for n in (got[name, arm] for arm in ARMS)]
        print(f"| {name} | {correct} | " + " | ".join(cells) + " |")
    Path("runs").mkdir(exist_ok=True)
    Path("runs/compare.json").write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
