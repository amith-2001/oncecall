"""`oncecall demo`: one call, a real crash, and what the bank's ledger says afterwards."""

import argparse
import tempfile
from pathlib import Path

from oncecall.bench.world import World


def demo(crash: str, mode: str) -> None:
    side = crash.split(".")[0]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        w = World(Path(tmp), mode)
        try:
            print("Starting the bank and the gateway...")
            w.start(**({f"{side}_crash": crash} if crash else {}))
            say("Caller", "Cancel my card and send a new one.")
            asked = w.ask_here("Cancel my card and send a new one.")
            say("Agent", asked["text"])
            say("Caller", "Yes.")
            working = w.spawn("confirm", asked["request_id"])
            if crash:
                server = getattr(w, side)
                if not server.died(30):
                    raise SystemExit(f"{crash} was never reached")
                print(f"\n  !! The {side} was killed at {crash}. Restarting it.\n")
                server.start()
            say("Agent", w.reply(working)["text"])
            print("\n  (the line drops and the caller rings back)\n")
            say("Caller", "Hello, I need a replacement card please.")
            say("Agent", w.ask_here("Hello, I need a replacement card please.", "call-2")["text"])
            say("Caller", "No, that's all.")
            print(f"\nNew cards in the bank's ledger: {w.count('issue_replacement')}")
            print(f"Cancelled cards in the bank's ledger: {w.count('cancel_card')}")
        finally:
            w.stop()


def say(who: str, text: str) -> None:
    print(f"{who + ':':8}{text}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="oncecall")
    d = p.add_subparsers(dest="command", required=True).add_parser("demo", help="run one call and crash it")
    d.add_argument("--crash", default="gateway.after_bank#2",
                   help='a gateway or bank crash point, or "" for none (default: %(default)s)')
    d.add_argument("--mode", choices=["native_key", "lookup", "none"], default="native_key",
                   help="what the bank supports")
    a = p.parse_args(argv)
    demo(a.crash, a.mode)


if __name__ == "__main__":
    main()
