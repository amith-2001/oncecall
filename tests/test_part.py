"""One part on its own, the way it runs in a container."""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from oncecall.procs import answers, free_port, python_command


@pytest.fixture
def bank(tmp_path):
    port, running = free_port(), []
    python, env = python_command()  # so that killing it kills the bank itself, on Windows too

    def start(*extra):
        p = subprocess.Popen([python, "-m", "oncecall.part", "--data", str(tmp_path), "bank",
                              "--port", str(port), "--db", str(tmp_path / "bank.db"), *extra],
                             env={**os.environ, **env})
        running.append(p)
        end = time.monotonic() + 30
        while not answers(port):
            assert p.poll() is None and time.monotonic() < end, "the bank did not start"
            time.sleep(0.05)
        return p
    start.port, start.data = port, tmp_path
    yield start
    for p in running:
        p.kill()
        p.wait()


def events(data):
    path = data / "events.jsonl"
    return [(e["part"], e["what"]) for e in map(json.loads, path.read_text().splitlines())] if path.exists() else []


def test_a_part_that_was_killed_says_so_when_it_is_started_again(bank):
    first = bank()
    assert events(bank.data) == []
    first.kill()
    first.wait()
    bank()
    assert events(bank.data) == [("bank", "died"), ("bank", "restarted")]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no polite way to stop a program")
def test_a_part_that_was_stopped_on_purpose_was_not_killed(bank):
    first = bank()
    first.terminate()
    assert first.wait(10) == 0
    bank()
    assert events(bank.data) == []


def ask_as(name, address, port):
    """Knock on a server using this name for it. 421 means it only answers to its own computer."""
    r = urllib.request.Request(f"http://{address}:{port}/mcp", b"{}", {"Host": f"{name}:{port}", "Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(r, timeout=10).status
    except urllib.error.HTTPError as e:
        return e.code


def test_a_part_answers_to_its_container_name_only_when_told_where_to_listen(tmp_path):
    """127.0.0.2 stands in for a container's address: it isn't "this computer", and never leaves it."""
    from oncecall.procs import Proc

    bank = Proc("oncecall.bank.server", "--db", str(tmp_path / "bank.db"), log=tmp_path / "bank.log")
    gateway = Proc("oncecall.gateway.server", "--log", str(tmp_path / "log.db"), "--bank", bank.url, log=tmp_path / "g.log")
    try:
        for name, part in (("bank", bank), ("gateway", gateway)):
            part.start()
            assert ask_as(name, "127.0.0.1", part.port) == 421
            part.stop()
            part.cmd += ["--host", "127.0.0.2"]
            part.launch()
            end = time.monotonic() + 30
            while True:
                try:
                    assert ask_as(name, "127.0.0.2", part.port) != 421
                    break
                except (urllib.error.URLError, ConnectionError):
                    assert part.proc.poll() is None and time.monotonic() < end, part.log.read_text()
                    time.sleep(0.1)
    finally:
        gateway.stop()
        bank.stop()
