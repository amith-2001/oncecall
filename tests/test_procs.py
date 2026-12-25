import random
import subprocess
import sys

from oncecall.procs import free_port

PICK = "import random; random.seed(7); from oncecall.procs import free_port; print(free_port())"


def test_two_programs_never_get_the_same_port():
    """A port is taken from the moment it is given out, not from when a server starts using it.

    Otherwise two test runs can share one gateway, and one's request lands in the other's bank.
    """
    state = random.getstate()
    random.seed(7)
    try:
        mine = free_port()
    finally:
        random.setstate(state)
    theirs = int(subprocess.run([sys.executable, "-c", PICK], capture_output=True, text=True, check=True).stdout)
    assert theirs != mine
