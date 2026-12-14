from itertools import count
from time import monotonic, sleep

import pytest


@pytest.fixture
def progress_probes():
    """Each observation needs a new command ID to avoid replaying an old receipt."""
    ids = count(2)

    def probes():
        deadline = monotonic() + 5
        while monotonic() < deadline:
            yield str(next(ids))
            sleep(0.02)
        pytest.fail("running counter did not advance within five seconds")

    return probes
