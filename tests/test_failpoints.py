import os
import subprocess
import sys

CODE = "from oncecall import failpoints; failpoints.hit('here'); print('survived')"


def run(point):
    env = {**os.environ, "ONCECALL_CRASH_AT": point}
    return subprocess.run([sys.executable, "-c", CODE], env=env, capture_output=True, text=True)


def test_process_dies_at_the_named_point():
    out = run("here")
    assert out.returncode != 0
    assert "survived" not in out.stdout


def test_other_points_do_nothing():
    out = run("elsewhere")
    assert (out.returncode, out.stdout.strip()) == (0, "survived")
