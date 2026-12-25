"""Runs the bank, the gateway and the phone line, and starts any of them again when it dies."""

import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

from oncecall.procs import Proc


class System:
    def __init__(self, data: Path, port: int = 8790, model: str = "sonnet", mode: str = "native_key") -> None:
        data.mkdir(parents=True, exist_ok=True)
        self.data = data
        os.environ["ONCECALL_CRASH_FILE"] = str((data / "crash").resolve())
        (data / "crash").unlink(missing_ok=True)
        bank = Proc("oncecall.bank.server", "--db", str(data / "bank.db"), "--mode", mode,
                    log=data / "bank.log", port=port + 2)
        gateway = Proc("oncecall.gateway.server", "--log", str(data / "log.db"), "--bank", bank.url, "--mode", mode,
                       "--read-only", "get_cards", log=data / "gateway.log", port=port + 1)
        phone = Proc("oncecall.voice.server", "--data", str(data), "--gateway", gateway.url, "--model", model,
                     log=data / "phone.log", port=port)
        self.parts = {"bank": bank, "gateway": gateway, "agent": phone}
        self.url = f"http://127.0.0.1:{port}"

    def start(self) -> None:
        for part in self.parts.values():
            part.launch()
        for part in self.parts.values():
            part.ready()

    def check(self) -> list[str]:
        """Restart whatever died, and say what that was."""
        dead = [name for name, part in self.parts.items() if part.proc.poll() is not None]
        for name in dead:
            self._note(name, "died")
            self.parts[name].start()
            self._note(name, "restarted")
        return dead

    def stop(self) -> None:
        for part in reversed(self.parts.values()):
            part.stop()

    def _note(self, name: str, what: str) -> None:
        with (self.data / "events.jsonl").open("a") as f:
            f.write(json.dumps({"at": datetime.now().strftime("%H:%M:%S"), "part": name, "what": what}) + "\n")


def set_aside(data: Path) -> Path | None:
    """Start with an empty bank, keeping the old records next to it."""
    if not data.exists() or not any(data.iterdir()):
        return None
    old = data.with_name(f"{data.name}-{datetime.now():%Y%m%d-%H%M%S}")
    shutil.move(data, old)
    return old


def run(system: System, on_restart=print) -> None:
    try:
        system.start()
        while True:
            for name in system.check():
                on_restart(f"The {name} died and was started again.")
            time.sleep(0.2)
    finally:
        system.stop()
