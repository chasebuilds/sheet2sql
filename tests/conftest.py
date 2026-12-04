from pathlib import Path

import pytest

from sheet2sql import analyze, build_plan
from sheet2sql.synth import generate

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def corpus(tmp_path_factory):
    return generate(tmp_path_factory.mktemp("corpus"), seed=1)


@pytest.fixture(scope="session")
def analysis(corpus):
    return analyze(corpus["paths"])


@pytest.fixture()
def plan(corpus):
    # Plans mutate their datasets, so each test gets a fresh one.
    return build_plan(analyze(corpus["paths"]))
