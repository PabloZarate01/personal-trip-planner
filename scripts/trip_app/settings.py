"""The app's own settings: where your trips folder is and how to show prices.

They are personal, so they live outside the repository: ``$TRIP_PLANNER_CONFIG``, else
``$XDG_CONFIG_HOME/trip-planner/app.toml``, else ``~/.config/trip-planner/app.toml``.

    trips_dir = "~/Obsidian/My vault/trips"

    [currency]
    show_in = "MXN"            # also show prices in this currency
    as_of = 2026-11-16         # when you checked the rates
    rates = { USD = 18.6 }     # units of show_in per unit of each currency

    [web]
    tailnet_hosts = ["my-mac.example-tailnet.ts.net"]  # see README, "Open it from your phone"
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from trip_offers.money import ExchangeRates

CONFIG_ENV = "TRIP_PLANNER_CONFIG"
TRIPS_DIR_ENV = "TRIP_PLANNER_TRIPS_DIR"
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
# A machine's MagicDNS name on a tailnet: "my-mac.example-tailnet.ts.net".
_TAILNET_HOST_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net$")


class SettingsError(Exception):
    """The settings file can't be read, or a value is invalid."""


@dataclass(frozen=True, slots=True)
class Settings:
    trips_dir: Path | None = None
    exchange: ExchangeRates | None = None
    # Tailscale names the app also answers on, besides localhost. See ``security``.
    tailnet_hosts: tuple[str, ...] = ()


def default_settings_path() -> Path:
    override = os.environ.get(CONFIG_ENV)
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "trip-planner" / "app.toml"


def currency_code(value: Any) -> str:
    """A three-letter currency code, upper-cased. Raises ``SettingsError`` otherwise."""
    if not isinstance(value, str) or not _CURRENCY_RE.match(value.strip().upper()):
        raise SettingsError(f"not a currency code: {value!r} (use three letters, like MXN)")
    return value.strip().upper()


def rate_value(value: Any) -> Decimal:
    """A positive exchange rate. Raises ``SettingsError`` otherwise."""
    try:
        rate = Decimal(str(value).strip())
    except InvalidOperation:
        raise SettingsError(f"not a number: {value!r}") from None
    if isinstance(value, bool) or not rate.is_finite() or rate <= 0:
        raise SettingsError(f"an exchange rate must be a positive number, not {value!r}")
    return rate


def _exchange(data: Any, path: Path) -> ExchangeRates | None:
    if data is None:
        return None
    if not isinstance(data, dict):
        raise SettingsError(f"{path}: [currency] must be a table")
    try:
        target = currency_code(data.get("show_in"))
        raw_rates = data.get("rates", {})
        if not isinstance(raw_rates, dict):
            raise SettingsError("rates must be a table such as { USD = 18.6 }")
        rates = {currency_code(code): rate_value(rate) for code, rate in raw_rates.items()}
    except SettingsError as exc:
        raise SettingsError(f"{path}: [currency] {exc}") from None
    as_of = data.get("as_of")
    if as_of is not None and not isinstance(as_of, date):
        raise SettingsError(f"{path}: [currency] as_of must be a date such as 2026-11-16")
    return ExchangeRates(target, rates, as_of)


def tailnet_host(value: Any) -> str:
    """A Tailscale MagicDNS name, lower-cased. Raises ``SettingsError`` otherwise."""
    host = value.strip().lower().rstrip(".") if isinstance(value, str) else ""
    if len(host) > 253 or not _TAILNET_HOST_RE.match(host):
        raise SettingsError(
            f"not a Tailscale name: {value!r} (use the machine's name ending in .ts.net)"
        )
    return host


def _tailnet_hosts(data: Any, path: Path) -> tuple[str, ...]:
    if data is None:
        return ()
    hosts = data.get("tailnet_hosts", []) if isinstance(data, dict) else None
    if not isinstance(hosts, list):
        raise SettingsError(f"{path}: [web] tailnet_hosts must be a list of names")
    try:
        return tuple(dict.fromkeys(tailnet_host(host) for host in hosts))
    except SettingsError as exc:
        raise SettingsError(f"{path}: [web] {exc}") from None


def load_settings(path: Path) -> Settings:
    """Read the settings file. ``$TRIP_PLANNER_TRIPS_DIR`` overrides ``trips_dir``."""
    data: dict[str, Any] = {}
    if path.exists():
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise SettingsError(f"cannot read {path}: {exc}") from exc
    trips_dir = os.environ.get(TRIPS_DIR_ENV) or data.get("trips_dir")
    if trips_dir is not None and not isinstance(trips_dir, str):
        raise SettingsError(f"{path}: trips_dir must be a string")
    return Settings(
        trips_dir=Path(trips_dir).expanduser() if trips_dir else None,
        exchange=_exchange(data.get("currency"), path),
        tailnet_hosts=_tailnet_hosts(data.get("web"), path),
    )


def _file_settings(path: Path) -> Settings:
    """What the file says, ignoring the environment override, for rewriting it."""
    saved = os.environ.pop(TRIPS_DIR_ENV, None)
    try:
        return load_settings(path)
    except SettingsError:
        return Settings()
    finally:
        if saved is not None:
            os.environ[TRIPS_DIR_ENV] = saved


def render_settings(settings: Settings) -> str:
    """The settings as TOML, with comments. JSON strings are valid TOML basic strings."""
    lines = ["# Settings for `trip-planner web`. This file is personal: keep it out of git.", ""]
    if settings.trips_dir is not None:
        lines += [
            "# The folder where the travel-planner-pro skill writes trips, usually",
            "# <your Obsidian vault>/trips. The app only reads it.",
            f"trips_dir = {json.dumps(str(settings.trips_dir))}",
            "",
        ]
    exchange = settings.exchange
    if exchange is not None:
        rates = ", ".join(f"{code} = {rate}" for code, rate in sorted(exchange.rates.items()))
        lines += [
            "# Prices are also shown in this currency, at these rates (units per 1 unit).",
            "[currency]",
            f"show_in = {json.dumps(exchange.target)}",
        ]
        if exchange.as_of is not None:
            lines.append(f"as_of = {exchange.as_of.isoformat()}")
        lines += [f"rates = {{ {rates} }}", ""]
    if settings.tailnet_hosts:
        hosts = ", ".join(json.dumps(host) for host in settings.tailnet_hosts)
        lines += [
            "# Tailscale names the app also answers on, through `tailscale serve`.",
            "[web]",
            f"tailnet_hosts = [{hosts}]",
            "",
        ]
    return "\n".join(lines)


def save_settings(path: Path, settings: Settings) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_settings(settings), encoding="utf-8")


def save_trips_dir(path: Path, trips_dir: Path) -> None:
    """Change ``trips_dir`` and keep the other settings."""
    save_settings(path, replace(_file_settings(path), trips_dir=trips_dir))


def save_exchange(path: Path, exchange: ExchangeRates | None) -> None:
    """Change the currency settings and keep the other settings."""
    save_settings(path, replace(_file_settings(path), exchange=exchange))
