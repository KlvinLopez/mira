"""The Start menu's way in: which tool runs, with which arguments, and the climb to administrator."""

import sys

import pytest

from mira import i18n, launch


@pytest.fixture
def ran(monkeypatch):
    seen = {}

    def fake(name):
        def run():
            seen.update(tool=name, argv=list(sys.argv))
            return 0
        return run

    import mira.app
    import mira.orillas
    import mira.probar
    monkeypatch.setattr(mira.app, "main", fake("app"))
    monkeypatch.setattr(mira.probar, "main", fake("probar"))
    monkeypatch.setattr(mira.orillas, "main", fake("orillas"))
    monkeypatch.setattr(launch.ctypes.windll.kernel32, "SetConsoleTitleW", lambda title: None, raising=False)
    monkeypatch.setattr(sys, "argv", ["launch"])
    return seen


def test_each_tool_gets_its_own_arguments(ran):
    assert launch.main([]) == 0 and ran == {"tool": "app", "argv": ["mira"]}
    assert launch.main(["probar", "--pantallas"]) == 0 and ran == {"tool": "probar", "argv": ["mira probar", "--pantallas"]}
    assert launch.main(["orillas", "DISPLAY1"]) == 0 and ran == {"tool": "orillas", "argv": ["mira orillas", "DISPLAY1"]}
    assert launch.main(["--config", "x.toml"]) == 0 and ran["argv"] == ["mira", "--config", "x.toml"]


def test_admin_climbs_once_and_says_so_when_declined(ran, monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(launch, "is_admin", lambda: False)
    monkeypatch.setattr(launch, "elevate", lambda args: asked.append(args) or True)
    assert launch.main(["--admin", "probar"]) == 0 and asked == [["probar"]] and not ran  # the new window runs it

    i18n.use("en")
    monkeypatch.setattr(launch, "elevate", lambda args: False)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert launch.main(["--admin"]) == 1 and "not opened as administrator" in capsys.readouterr().out
    i18n.use("es")

    monkeypatch.setattr(launch, "is_admin", lambda: True)  # already there: just runs
    assert launch.main(["--admin"]) == 0 and ran["tool"] == "app"


def test_a_failure_keeps_the_window_open_until_enter(monkeypatch):
    import mira.app
    monkeypatch.setattr(mira.app, "main", lambda: (_ for _ in ()).throw(SystemExit("no tracker")))
    monkeypatch.setattr(launch.ctypes.windll.kernel32, "SetConsoleTitleW", lambda title: None, raising=False)
    waited = []
    monkeypatch.setattr("builtins.input", lambda prompt="": waited.append(prompt) or "")
    assert launch.main([]) == 1 and len(waited) == 1
