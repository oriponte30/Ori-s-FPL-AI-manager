import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import model  # noqa: E402
from tests.fake_data import World  # noqa: E402


@pytest.fixture(scope="session")
def world():
    return World(seed=7)


@pytest.fixture(scope="session")
def live(world):
    return pd.concat(world.live.values(), ignore_index=True)


@pytest.fixture(scope="session")
def out(world, live):
    return model.build_model(world.bootstrap(), world.fixtures_json(), live, None)


@pytest.fixture(scope="session")
def df(out):
    return out.df
