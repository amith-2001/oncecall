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


def test_a_point_can_name_which_visit_to_die_on():
    code = "from oncecall import failpoints as f; f.hit('here'); print('one', flush=True); f.hit('here'); print('two')"
    env = {**os.environ, "ONCECALL_CRASH_AT": "here#2"}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert (out.returncode != 0, out.stdout.strip()) == (True, "one")


def test_a_running_process_can_be_told_to_die_once(tmp_path):
    order = tmp_path / "crash"
    code = ("import os, pathlib\nfrom oncecall import failpoints as f\nf.hit('here'); print('one', flush=True)\n"
            "pathlib.Path(os.environ['ONCECALL_CRASH_FILE']).write_text('here')\nf.hit('there'); print('two', flush=True)\n"
            "f.hit('here'); print('three')")
    out = subprocess.run([sys.executable, "-c", code], env={**os.environ, "ONCECALL_CRASH_FILE": str(order)},
                         capture_output=True, text=True)
    assert (out.returncode != 0, out.stdout.split(), order.exists()) == (True, ["one", "two"], False)
