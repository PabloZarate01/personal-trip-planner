from __future__ import annotations

import pytest

from trip_offers.lib.robots import RobotsPolicy, RobotsResponse, origin_of

ROBOTS = """\
User-agent: *
Crawl-delay: 4
Disallow: /private/

User-agent: personal-trip-planner
Disallow: /no-bots/
"""


def policy_for(response: RobotsResponse) -> tuple[RobotsPolicy, list[str]]:
    seen: list[str] = []

    def fetch(url: str) -> RobotsResponse:
        seen.append(url)
        return response

    return RobotsPolicy("personal-trip-planner", fetch), seen


def test_obeys_rules_for_our_agent() -> None:
    policy, _ = policy_for(RobotsResponse(200, ROBOTS))
    assert policy.can_fetch("https://a.example/deals/")
    assert not policy.can_fetch("https://a.example/no-bots/page")


def test_wildcard_rules_apply_when_no_specific_group() -> None:
    policy = RobotsPolicy("other-bot", lambda _url: RobotsResponse(200, ROBOTS))
    assert not policy.can_fetch("https://a.example/private/x")
    assert policy.crawl_delay("https://a.example/") == 4.0


def test_fetches_robots_once_per_origin() -> None:
    policy, seen = policy_for(RobotsResponse(200, ROBOTS))
    policy.can_fetch("https://a.example/one")
    policy.can_fetch("https://a.example/two")
    policy.crawl_delay("https://a.example/three")
    assert seen == ["https://a.example/robots.txt"]


def test_missing_robots_allows_everything() -> None:
    policy, _ = policy_for(RobotsResponse(404))
    assert policy.can_fetch("https://a.example/anything")


@pytest.mark.parametrize("status", [500, 503, None])
def test_unreachable_robots_disallows_everything(status: int | None) -> None:
    policy, _ = policy_for(RobotsResponse(status))
    assert not policy.can_fetch("https://a.example/")


def test_origin_of_rejects_relative_urls() -> None:
    assert origin_of("https://a.example:8443/x?y") == "https://a.example:8443"
    with pytest.raises(ValueError, match="absolute"):
        origin_of("/relative")
