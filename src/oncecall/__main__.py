"""`oncecall start` opens the phone line. `oncecall demo` plays one typed call with a crash in it."""

import argparse
import shutil
import tempfile
import threading
import webbrowser
from pathlib import Path

from oncecall.agents.claude_agent import find_claude
from oncecall.bench.world import World
from oncecall.procs import answers
from oncecall.system import System, run, set_aside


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


def start(a: argparse.Namespace) -> None:
    if any(answers(a.port + i) for i in range(3)):
        raise SystemExit(f"Port {a.port} is taken. If oncecall is already running, open http://127.0.0.1:{a.port}")
    if a.model != "keywords" and not find_claude():
        raise SystemExit("Claude Code isn't installed. Install it and sign in, or add --model keywords")
    if a.fresh and (old := set_aside(a.data)):
        print(f"Kept the old records in {old}")
    system = System(a.data, a.port, a.model, a.mode)
    print(f"Card line: {system.url}  (records in {a.data.resolve()})\nPress Ctrl+C to stop.")
    if not a.no_browser:
        threading.Thread(target=_open_when_ready, args=(system.url, a.port), daemon=True).start()
    try:
        run(system)
    except KeyboardInterrupt:
        print("Stopped. Your records are kept.")


def _open_when_ready(url: str, port: int) -> None:
    pause = threading.Event()
    while not answers(port):
        pause.wait(0.2)
    chrome = shutil.which("chrome") or next(
        (str(p) for p in [Path("C:/Program Files/Google/Chrome/Application/chrome.exe")] if p.exists()), None)
    if chrome:  # Chrome can listen; many other browsers can't
        webbrowser.register("oncecall-chrome", None, webbrowser.BackgroundBrowser(chrome))
        webbrowser.get("oncecall-chrome").open(url)
    else:
        webbrowser.open(url)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="oncecall")
    commands = p.add_subparsers(dest="command", required=True)
    modes = ["native_key", "lookup", "none"]
    s = commands.add_parser("start", help="open the phone line and talk to it")
    s.add_argument("--port", type=int, default=8790)
    s.add_argument("--data", type=Path, default=Path("data"), help="where the records live (default: %(default)s)")
    s.add_argument("--fresh", action="store_true", help="start with an empty bank; the old records are kept")
    s.add_argument("--model", default="sonnet", help='a Claude model, or "keywords" (default: %(default)s)')
    s.add_argument("--mode", choices=modes, default="native_key", help="what the bank supports")
    s.add_argument("--no-browser", action="store_true")
    d = commands.add_parser("demo", help="play one typed call and crash it")
    d.add_argument("--crash", default="gateway.after_bank#2",
                   help='a gateway or bank crash point, or "" for none (default: %(default)s)')
    d.add_argument("--mode", choices=modes, default="native_key", help="what the bank supports")
    a = p.parse_args(argv)
    if a.command == "start":
        start(a)
    else:
        demo(a.crash, a.mode)


if __name__ == "__main__":
    main()
