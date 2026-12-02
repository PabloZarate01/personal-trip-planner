from __future__ import annotations

import pytest

from trip_offers.lib.ratelimit import RateLimiter


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> Clock:
    return Clock()


def test_first_request_does_not_wait(clock: Clock) -> None:
    limiter = RateLimiter(2.0, clock=clock, sleep=clock.sleep)
    assert limiter.wait("a.example") == 0.0


def test_second_request_waits_for_interval(clock: Clock) -> None:
    limiter = RateLimiter(2.0, clock=clock, sleep=clock.sleep)
    limiter.wait("a.example")
    clock.now += 0.5
    assert limiter.wait("a.example") == pytest.approx(1.5)


def test_hosts_are_independent(clock: Clock) -> None:
    limiter = RateLimiter(2.0, clock=clock, sleep=clock.sleep)
    limiter.wait("a.example")
    assert limiter.wait("b.example") == 0.0


def test_crawl_delay_wins_when_larger(clock: Clock) -> None:
    limiter = RateLimiter(1.0, clock=clock, sleep=clock.sleep)
    limiter.wait("a.example")
    assert limiter.wait("a.example", at_least=5.0) == pytest.approx(5.0)


def test_default_wins_when_crawl_delay_is_smaller(clock: Clock) -> None:
    limiter = RateLimiter(3.0, clock=clock, sleep=clock.sleep)
    limiter.wait("a.example")
    assert limiter.wait("a.example", at_least=1.0) == pytest.approx(3.0)


def test_rejects_negative_interval() -> None:
    with pytest.raises(ValueError, match="positive"):
        RateLimiter(-1)
