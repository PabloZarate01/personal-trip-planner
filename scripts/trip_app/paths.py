"""Where the app keeps its data: outside the repository, in the user's data folder."""

from __future__ import annotations

import os
from pathlib import Path

DATA_DIR_ENV = "TRIP_PLANNER_DATA_DIR"
DATABASE_NAME = "app.db"


def default_data_dir() -> Path:
    """``$TRIP_PLANNER_DATA_DIR``, else ``$XDG_DATA_HOME/trip-planner``, else
    ``~/.local/share/trip-planner``."""
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    return base / "trip-planner"
