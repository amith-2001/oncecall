"""Named places where a test or demo can kill this process for real."""

import os
import signal
from collections import Counter
from pathlib import Path

_visits: Counter[str] = Counter()


def hit(name: str) -> None:
    """Terminate this process now if ONCECALL_CRASH_AT names this point.

    "name" means the first visit and "name#2" the second. No exception is raised
    and no cleanup runs, exactly like a crash.

    A running process can be told to die too: write the name into the file at ONCECALL_CRASH_FILE.
    The file is removed first, so it dies once.
    """
    _visits[name] += 1
    point, _, visit = os.environ.get("ONCECALL_CRASH_AT", "").partition("#")
    if (point == name and _visits[name] == int(visit or 1)) or _armed(name):
        os.kill(os.getpid(), getattr(signal, "SIGKILL", signal.SIGTERM))


def _armed(name: str) -> bool:
    path = os.environ.get("ONCECALL_CRASH_FILE")
    try:
        if not path or Path(path).read_text() != name:
            return False
        Path(path).unlink()
        return True
    except OSError:
        return False
