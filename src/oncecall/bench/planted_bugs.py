"""Break a temporary copy of the code on purpose. The crash matrix must catch every bug.

Run from the repo root: python -m oncecall.bench.planted_bugs
"""

import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).parents[3]


@dataclass(frozen=True)
class Bug:
    name: str
    file: str
    old: str
    new: str
    test: str
    symptom: str


BUGS = [
    Bug("send again when unsure", "gateway/core.py",
        'if found == "absent" and self.mode == "native_key":', 'if found != "landed":',
        "test_server_killed[gateway.after_bank#2-none]", "acted twice"),
    Bug("ignore that the log already had an entry", "gateway/core.py",
        "before = self.log.get(key)", "before = None",
        "test_server_killed[gateway.after_bank#2-lookup]", "acted twice"),
    Bug("new key on every attempt", "orchestrator/store.py",
        'return f"{self.request_id}:{self.idx}"', "return uuid.uuid4().hex",
        "test_worker_killed[orch.after_action_1]", "acted twice"),
    Bug("say done when unsure", "orchestrator/workflow.py",
        "else a.tool: a.state for a in actions}", 'else a.tool: "done" for a in actions}',
        "test_server_killed[bank.before_commit#1-none]", "but it wasn't"),
    Bug("forget earlier calls", "orchestrator/store.py",
        '"""Actions this customer confirmed since then that happened, or may have."""', "return []",
        "test_worker_killed[orch.before_reply]", "assert 'confirm' in"),
]


def caught(bug: Bug) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        src = Path(tmp) / "src"
        shutil.copytree(ROOT / "src", src, ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
        target = src / "oncecall" / bug.file
        code = target.read_text(encoding="utf-8")
        if code.count(bug.old) != 1:
            return False, "the planted bug no longer fits the code; update it"
        target.write_text(code.replace(bug.old, bug.new), encoding="utf-8")
        out = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-n", "0", "-p", "no:cacheprovider",
             f"tests/test_crash_matrix.py::{bug.test}"],
            cwd=ROOT, env={**os.environ, "PYTHONPATH": str(src)}, capture_output=True, text=True)
    if out.returncode == 0:
        return False, "the test still passed"
    return bug.symptom in out.stdout, "caught" if bug.symptom in out.stdout else out.stdout[-1500:]


def main() -> None:
    with ThreadPoolExecutor(len(BUGS)) as pool:
        results = list(pool.map(caught, BUGS))
    for bug, (ok, why) in zip(BUGS, results):
        print(f"{'caught' if ok else 'MISSED':8}{bug.name}" + ("" if ok else f"\n        {why}"))
    sys.exit(not all(ok for ok, _ in results))


if __name__ == "__main__":
    main()
