"""Words in a note that ask for something: to verify, to decide, or that leave a time open."""

from __future__ import annotations

import re

from trip_app.plan.dates import fold

VERIFY = re.compile(
    r"\b(verificar|verifica|verify|confirmar|confirma|confirm|por confirmar|tbc"
    r"|fuentes distintas|sources differ|differing sources)\b"
)
DECIDE = re.compile(r"\b(decidir|decide|elegir|elige|choose|pick|por decidir|tbd|to decide)\b")
# A plan that isn't settled yet: "Por definir", "Forma y hora pendientes", "TBD".
UNSETTLED = re.compile(r"\b(por definir|pendientes?|tbd|to be decided|not set)\b")


def asks(pattern: re.Pattern[str], text: str) -> bool:
    """Whether ``text`` has one of the pattern's words, ignoring case and accents."""
    return pattern.search(fold(text)) is not None
