"""Start, kill and restart the real server processes."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def python_command() -> tuple[str, dict[str, str]]:
    """The interpreter to run, and the environment it needs.

    On Windows a virtual environment's python.exe only launches the real one, which
    outlives the kill for a moment. Start the real interpreter directly, as multiprocessing does.
    """
    base = getattr(sys, "_base_executable", sys.executable)
    if sys.platform == "win32" and base != sys.executable:
        return base, {"__PYVENV_LAUNCHER__": sys.executable}
    return sys.executable, {}


class Proc:
    """One server process on a fixed port, so a restart keeps its address."""

    def __init__(self, module: str, *args: str, log: Path) -> None:
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        python, self.env = python_command()
        self.cmd = [python, "-m", module, "--port", str(self.port), *args]
        self.log = log
        self.proc: subprocess.Popen | None = None

    def start(self, crash_at: str = "") -> "Proc":
        return self.launch(crash_at).ready()

    def launch(self, crash_at: str = "") -> "Proc":
        env = {**os.environ, **self.env, "ONCECALL_CRASH_AT": crash_at}
        with self.log.open("ab") as out:
            self.proc = subprocess.Popen(self.cmd, env=env, stdout=out, stderr=out)
        return self

    def ready(self) -> "Proc":
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"{self.cmd[2]} exited early:\n{self.log.read_text()[-2000:]}")
            with socket.socket() as s:
                s.settimeout(0.1)
                if s.connect_ex(("127.0.0.1", self.port)) == 0:
                    return self
            time.sleep(0.05)
        raise TimeoutError(f"{self.cmd[2]} did not start")

    def died(self, timeout: float = 10) -> bool:
        try:
            self.proc.wait(timeout)
            return True
        except subprocess.TimeoutExpired:
            return False

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
