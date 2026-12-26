import time

from neur_automata.models import Control
from neur_automata.simulator import Simulator


def test_expired_lease_releases_actuation():
    simulator = Simulator()
    assert simulator.apply(
        Control(
            session=simulator.session,
            based_on_seq=0,
            revision=1,
            takeover=True,
            target="machine-2",
            fire=True,
            lease_ms=10,
        )
    )
    simulator.step(1.0, time.monotonic() + 1)
    assert simulator.command is None
