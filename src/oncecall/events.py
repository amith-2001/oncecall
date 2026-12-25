"""What was killed and started again, for the page to show."""

import json
from datetime import UTC, datetime
from pathlib import Path

FILE = "events.jsonl"


def note(data: Path, part: str, what: str) -> None:
    # With its time zone, because a container's clock is rarely set to the caller's.
    line = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "part": part, "what": what}
    with (data / FILE).open("a") as f:
        f.write(json.dumps(line) + "\n")


def latest(data: Path, count: int) -> list[dict]:
    """The newest first."""
    path = data / FILE
    return [json.loads(line) for line in path.read_text().splitlines()[-count:]][::-1] if path.exists() else []
