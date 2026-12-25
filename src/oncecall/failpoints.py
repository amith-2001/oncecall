"""Named places where a test or demo can kill this process for real."""

import os
import signal
from collections import Counter

_visits: Counter[str] = Counter()


def hit(name: str) -> None:
    """Terminate this process now if ONCECALL_CRASH_AT names this point.

    "name" means the first visit and "name#2" the second. No exception is raised
    and no cleanup runs, exactly like a crash.
    """
    _visits[name] += 1
    point, _, visit = os.environ.get("ONCECALL_CRASH_AT", "").partition("#")
    if point == name and _visits[name] == int(visit or 1):
        os.kill(os.getpid(), getattr(signal, "SIGKILL", signal.SIGTERM))
