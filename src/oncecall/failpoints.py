"""Named places where a test or demo can kill this process for real."""

import os
import signal


def hit(name: str) -> None:
    """Terminate this process now if ONCECALL_CRASH_AT names this point.

    No exception is raised and no cleanup runs, exactly like a crash.
    """
    if os.environ.get("ONCECALL_CRASH_AT") == name:
        os.kill(os.getpid(), getattr(signal, "SIGKILL", signal.SIGTERM))
