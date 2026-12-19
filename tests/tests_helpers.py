"""Small helpers shared by the tests."""


def bare_app(monkeypatch):
    """A Mira with no windows, hook or tracker, whose log lines are collected."""
    from mira import app, win

    monkeypatch.setattr(win, "button", lambda which, down: None)
    monkeypatch.setattr(win, "move_pointer", lambda x, y: None)
    a = app.Mira.__new__(app.Mira)
    lines = []
    a.log = type("Log", (), {"write": lambda self, line: lines.append(line)})()
    a.voice = a.view = a.lens = a.dwell = a.snapping = a.ring = None
    a.point = None
    return a, lines
