from groktalk.link.mock import MockTransport
from groktalk.types import LinkState


def test_fake_clock_marks_link_lost_after_keepalive_stops():
    link = MockTransport(lose_after_s=3.5)
    link.connect()
    link.observe_keepalive(1.0)
    assert link.tick(4.0) is LinkState.CONNECTED
    assert link.tick(4.6) is LinkState.LOST
    link.observe_keepalive(5.0)
    assert link.state is LinkState.CONNECTED
