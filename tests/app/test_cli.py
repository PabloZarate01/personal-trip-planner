from __future__ import annotations

from typing import Any

import pytest

from trip_app import cli


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    calls: dict[str, Any] = {}
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kwargs: calls.update(kwargs))
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: calls.update(opened=url))
    return calls


def test_web_listens_on_loopback_only(served: dict[str, Any]) -> None:
    assert cli.main(["web", "--no-browser", "--port", "9000"]) == 0
    assert served["host"] == "127.0.0.1"
    assert served["port"] == 9000
    assert "opened" not in served


def test_web_rejects_privileged_ports(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["web", "--port", "80"])
    assert "between 1024 and 65535" in capsys.readouterr().err


def test_paths_lists_data_outside_the_repo(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["paths"]) == 0
    out = capsys.readouterr().out
    assert "App settings" in out
    assert "Calendar config" in out
    assert "app.db" in out
    assert "Page cache" in out
