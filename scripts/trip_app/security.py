"""Keep the app local: answer only on loopback hosts and refuse cross-site writes.

The server binds to 127.0.0.1, but a web page you visit could still point a DNS name at
127.0.0.1 (DNS rebinding) or submit a form to it (CSRF). So every request must name a
loopback host, and requests that change something must come from the app's own pages.

The one exception is a Tailscale name listed in the settings (``[web] tailnet_hosts``), for
``tailscale serve``: it forwards requests from your own devices on the tailnet to 127.0.0.1
and keeps their Host header. Only names under ``.ts.net`` can be listed, and Tailscale
controls those names, so a web page can't rebind one to your machine.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _hostname(netloc: str) -> str | None:
    try:
        return urlsplit(f"//{netloc}").hostname
    except ValueError:
        return None


def is_same_origin(headers: Headers) -> bool:
    """True when a state-changing request comes from this app's own pages.

    Browsers send ``Sec-Fetch-Site`` and ``Origin``; only ``same-origin`` (or ``none``, a
    request the user typed) is accepted. Clients that send neither, such as curl, are local
    programs and are allowed.
    """
    site = headers.get("sec-fetch-site")
    if site is not None and site not in {"same-origin", "none"}:
        return False
    origin = headers.get("origin")
    if origin is None:
        return True
    return urlsplit(origin).netloc == headers.get("host")


class LocalOnlyMiddleware:
    def __init__(self, app: ASGIApp, tailnet_hosts: frozenset[str] = frozenset()) -> None:
        self.app = app
        self.hosts = LOOPBACK_HOSTS | tailnet_hosts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if _hostname(headers.get("host", "")) not in self.hosts:
            response = PlainTextResponse("This app only answers on localhost.", status_code=400)
        elif scope["method"] not in SAFE_METHODS and not is_same_origin(headers):
            response = PlainTextResponse("Cross-site request refused.", status_code=403)
        else:
            await self.app(scope, receive, send)
            return
        await response(scope, receive, send)
