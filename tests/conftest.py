import pytest

from oncecall.bench.world import World


@pytest.fixture
def world(tmp_path):
    made = []

    def make(mode="native_key"):
        made.append(World(tmp_path, mode))
        return made[-1]
    yield make
    for w in made:
        w.stop()
