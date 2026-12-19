"""Offline tests for mira/freefall_voz.py (the optional Freefall voice): no microphone, no model."""

import sys
from pathlib import Path

from mira import freefall_voz as fv


def test_it_says_when_freefall_listens_and_when_it_asks():
    events = []
    watch = fv.Watch(lambda: events.append("ready"), lambda prompt: events.append(("ask", fv.what_it_asks(prompt))))
    watch.feed("brain: openrouter\r\nvoice: micro")
    assert events == []
    watch.feed("phone -> VAD -> parakeet:v3\r\n")
    assert events == ["ready"]
    watch.feed("[  0.062] voice: microphone -> VAD -> parakeet:v3\n")  # as Freefall 0.3.0 prints it
    watch.feed("[  9.100] voice final: 'que tal'\n")
    assert events == ["ready", "ready"]
    del events[1:]
    watch.feed("\n[confirm] type 'hola' into Gmail  (sends a message). Run it")
    watch.feed("? [y/N] ")
    asked = ("ask", "type 'hola' into Gmail  (sends a message).")
    assert events == ["ready", asked]  # once per question, even when it comes in pieces
    watch.feed("\nvoice final: 'listo'\n")
    assert events == ["ready", asked]


def test_a_freefall_that_closes_at_once_is_restarted_slower_and_slower():
    assert [fv.wait_after(n) for n in range(6)] == [0, 2, 5, 15, 30, 30]


def test_the_command_is_real_mode_and_local_on_request():
    assert fv.command(False, Path("ff.exe")) == ["ff.exe", "run", "--voice", "--live", "--yes-live"]
    assert fv.command(True, Path("ff.exe"))[-2:] == ["--provider", "ollama:qwen3-vl:4b"]


def test_freefalls_output_is_shown_as_it_comes_and_watched(monkeypatch, capsys):
    events = []
    monkeypatch.setattr(fv, "ready", lambda: events.append("ready"))
    monkeypatch.setattr(fv, "ask_in_window", lambda prompt: events.append("ask"))
    monkeypatch.setattr(fv.kernel32, "SetConsoleTitleW", lambda title: None)
    script = ("import sys; print('voice: microphone -> VAD -> parakeet:v3 ñ'); "
              "sys.stdout.write('[confirm] x? [y/N] '); sys.exit(3)")
    assert fv.run_once([sys.executable, "-c", script]) == 3
    assert events == ["ready", "ask"]
    out = capsys.readouterr().out
    assert "parakeet:v3 ñ" in out and out.endswith("[confirm] x? [y/N] ")


def test_hidden_freefall_asks_in_a_yes_no_box_and_gets_the_answer(monkeypatch, spanish):
    monkeypatch.setattr(fv, "ready", lambda: None)
    monkeypatch.setattr(fv, "_tones", lambda *notes: None)
    monkeypatch.setattr(fv.kernel32, "SetConsoleTitleW", lambda title: None)
    shown = []
    real = fv.ask_in_box

    def box_says(answer_id):
        monkeypatch.setattr(fv, "ask_in_box", lambda prompt, answer: real(
            prompt, answer, box=lambda text, title: shown.append(text) or answer_id))

    script = ("import sys; sys.stdout.write('[confirm] press delete (deletes a file). Run it? [y/N] '); "
              "sys.stdout.flush(); print('got', repr(sys.stdin.readline()))")
    box_says(fv.IDYES)
    fv.run_once([sys.executable, "-c", script], hidden=True)
    box_says(7)  # IDNO
    fv.run_once([sys.executable, "-c", script], hidden=True)
    assert shown[0] == "Freefall quiere hacer esto:\n\npress delete (deletes a file).\n\n¿Lo hago?"


def test_tasks_left_unfinished_do_not_reach_the_next_run(tmp_path):
    import sqlite3

    db = sqlite3.connect(tmp_path / "tasks.sqlite")
    db.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT, status TEXT, created REAL, updated REAL)")
    db.executemany("INSERT INTO tasks (title, status, created, updated) VALUES (?, ?, 0, 0)",
                   [("Abre el bloqueo.", "queued"), ("Abre el bloc de notas.", "done"), ("Nueva pestaña", "active")])
    db.commit()
    db.close()
    assert fv.forget_old_tasks(tmp_path) == 2
    rows = sqlite3.connect(tmp_path / "tasks.sqlite").execute("SELECT status FROM tasks").fetchall()
    assert rows == [("done",), ("done",), ("done",)]
    assert fv.forget_old_tasks(tmp_path / "nothing-here") == 0
