import os

import pytest

os.environ.setdefault("WARM", "0")

from grounds.campus import get_campus  # noqa: E402
from grounds.scenario import Scenario  # noqa: E402
from grounds.service import Service  # noqa: E402
from grounds.simulate import simulate  # noqa: E402
from grounds.store import MemoryStore  # noqa: E402

GAME = Scenario(title="Virginia Tech", weekend=True, weather={"kind": "rain", "start": 1020, "end": 1500},
                event={"venue_id": "scott-stadium", "attendees": 55_000, "start": 1140, "duration": 210})


@pytest.fixture(scope="session")
def campus():
    return get_campus()


@pytest.fixture(scope="session")
def service():
    return Service(MemoryStore())


@pytest.fixture(scope="session")
def game():
    return GAME


@pytest.fixture(scope="session")
def game_result(game):
    return simulate(game)


@pytest.fixture(scope="session")
def jpj():
    return Scenario(title="Louisville", event={"venue_id": "john-paul-jones-arena", "attendees": 13_000, "start": 1140, "duration": 130})


@pytest.fixture(scope="session")
def jpj_result(jpj):
    return simulate(jpj)
