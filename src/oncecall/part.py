"""Runs one part on its own, for when something else, such as Docker, starts it again.

    python -m oncecall.part --data /data bank --port 8000 --db /data/bank.db

`oncecall start` watches its parts and writes down when one is killed. Docker only restarts them.
So a part leaves a mark while it runs, and if the mark is still there next time, it was killed.
"""

import argparse
import importlib
import signal
import sys
from pathlib import Path

from oncecall import events

PARTS = {"bank": "oncecall.bank.server", "gateway": "oncecall.gateway.server", "agent": "oncecall.voice.server"}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data", type=Path, required=True, help="where all the parts keep their records")
    p.add_argument("part", choices=PARTS)
    p.add_argument("args", nargs=argparse.REMAINDER, help="passed on to the part")
    a = p.parse_args()

    a.data.mkdir(parents=True, exist_ok=True)
    mark = a.data / f"{a.part}.running"
    if mark.exists():
        events.note(a.data, a.part, "died")
        events.note(a.data, a.part, "restarted")
    mark.touch()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # asked to stop, which isn't dying
    sys.argv = [PARTS[a.part], *a.args]
    try:
        importlib.import_module(PARTS[a.part]).main()
    except (SystemExit, KeyboardInterrupt) as e:
        if not getattr(e, "code", 0):
            mark.unlink(missing_ok=True)
        raise
    mark.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
