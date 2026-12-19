"""Mira in Spanish and in English: the language setting, the twin settings files, and texts in each language.

Offline: no windows, no keyboard hook, no eye tracker. The language is set by each test (conftest.py),
never taken from this machine's Windows.
"""

import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from mira import app, calibrate, freefall_voz, i18n, orillas, paths, probar, screens, voice, zones
from mira.screens import Screen

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
TWINS = [(paths.DEFAULT_CONFIG, paths.DEFAULT_CONFIG_EN),
         (EXAMPLES / "tobii-et5-baseus.toml", EXAMPLES / "tobii-et5-baseus.en.toml")]

MAIN = Screen(r"\\.\DISPLAY1", 0, 0, 1920, 1080, True, "AUO90B7", (380, 220))
ABOVE = Screen(r"\\.\DISPLAY2", 0, -1080, 1920, 1080, False, "LEN61A6", (530, 300))
TALL = Screen(r"\\.\DISPLAY3", 1920, -1368, 1080, 1920, False, "LEN61A6", (300, 530))


# -- the setting ----------------------------------------------------------------
def test_the_language_setting_is_auto_unless_set_and_only_takes_its_three_choices(tmp_path):
    p = tmp_path / "m.toml"
    p.write_text("[buttons]\n", encoding="utf-8")
    assert app.load_config(p)["language"] == "auto"
    for choice in i18n.CHOICES:
        p.write_text(f'language = "{choice}"\n', encoding="utf-8")
        assert app.load_config(p)["language"] == choice
    for wrong in ('"fr"', '"ES"', '""', "1", '["es"]'):
        p.write_text(f"language = {wrong}\n", encoding="utf-8")
        with pytest.raises(SystemExit, match="language"):
            app.load_config(p)


def test_a_wrong_setting_is_explained_in_the_language_in_use(tmp_path):
    p = tmp_path / "m.toml"
    p.write_text('language = "fr"\n', encoding="utf-8")
    with pytest.raises(SystemExit, match='use "auto"'):
        app.load_config(p)
    i18n.use("es")
    with pytest.raises(SystemExit, match='usa "auto"'):
        app.load_config(p)
    p.write_text('ring = "sometimes"\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="ring = 'sometimes'; usa 'always'"):
        app.load_config(p)


def test_an_unknown_key_name_is_a_clear_message_not_a_crash(tmp_path):
    p = tmp_path / "m.toml"
    p.write_text('[buttons]\nNotAKey = "left_click"\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="mira.toml: unknown key 'NotAKey'"):
        app.load_config(p)


def test_the_language_is_read_before_the_rest_of_the_file(tmp_path):
    p = tmp_path / "m.toml"
    assert i18n.language_of(p) == "auto"  # no file yet
    p.write_text('language = "en"\nring = "sometimes"\n', encoding="utf-8")  # a mistake elsewhere: still read
    assert i18n.language_of(p) == "en"
    p.write_bytes('\ufefflanguage = "es"\n'.encode("utf-8"))  # Notepad's BOM
    assert i18n.language_of(p) == "es"
    for broken in ('language = "fr"\n', "language = = \n", "ring = 'click'\n"):
        p.write_text(broken, encoding="utf-8")
        assert i18n.language_of(p) == "auto"


# -- the twin files -------------------------------------------------------------
KEY_LINE = re.compile(r'^\s*("[^"]*"|[A-Za-z0-9_-]+)\s*=')


def key_lines(path: Path) -> list[str]:
    """The tables and keys of a settings file, in the order they are written."""
    found = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        text = line.strip()
        if text.startswith("["):
            found.append(text)
        elif (m := KEY_LINE.match(line)) and not text.startswith("#"):
            found.append(m.group(1))
    return found


@pytest.mark.parametrize("es, en", TWINS, ids=["defaults", "example"])
def test_the_spanish_and_english_files_hold_the_same_settings_in_the_same_order(es, en):
    a = tomllib.loads(es.read_text(encoding="utf-8-sig"))
    b = tomllib.loads(en.read_text(encoding="utf-8-sig"))
    assert a == b
    assert list(a.items()) == list(b.items())
    assert list(a.get("buttons", {}).items()) == list(b.get("buttons", {}).items())
    assert key_lines(es) == key_lines(en)
    assert key_lines(es)[0] == "language" and a["language"] == "auto"  # near the top, Windows' own by default
    assert app.load_config(en)["buttons"] == app.load_config(es)["buttons"]


@pytest.mark.parametrize("en", [en for _, en in TWINS], ids=["defaults", "example"])
def test_the_english_files_are_in_english(en):
    comments = "\n".join(line for line in en.read_text(encoding="utf-8").splitlines() if "#" in line)
    assert not re.search(r"[áéíóúñ¿¡]|\b(?:pantalla|botón|anillo|mirada)\b", comments, re.IGNORECASE)


@pytest.mark.parametrize("path", TWINS[1], ids=["es", "en"])
def test_the_example_names_no_ones_own_setup(path):
    text = path.read_text(encoding="utf-8")
    assert "85 cm" not in text and "tres pantallas" not in text and "three screens" not in text


# -- --init -----------------------------------------------------------------------
@pytest.fixture
def no_settings_yet(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(paths, "USER_CONFIG", tmp_path / "cfg" / "mira.toml")
    return paths.USER_CONFIG


def test_init_copies_the_defaults_in_the_language_in_use(no_settings_yet, capsys):
    i18n.use("en")
    assert app.init_config(None) == 0
    assert no_settings_yet.read_bytes() == paths.DEFAULT_CONFIG_EN.read_bytes()
    assert "Copied" in capsys.readouterr().out
    no_settings_yet.unlink()
    i18n.use("es")
    assert app.init_config(None) == 0
    assert no_settings_yet.read_bytes() == paths.DEFAULT_CONFIG.read_bytes()
    assert "Copié" in capsys.readouterr().out
    assert paths.default_config("en") == paths.DEFAULT_CONFIG_EN and paths.default_config("es") == paths.DEFAULT_CONFIG


@pytest.mark.parametrize("windows, template, said", [("en", paths.DEFAULT_CONFIG_EN, "Copied"),
                                                     ("es", paths.DEFAULT_CONFIG, "Copié")])
def test_mira_init_with_no_settings_yet_follows_the_language_of_windows(no_settings_yet, monkeypatch, capsys,
                                                                        windows, template, said):
    monkeypatch.setattr(i18n, "system_language", lambda: windows)  # the defaults say language = "auto"
    monkeypatch.setattr(sys, "argv", ["mira", "--init"])
    assert app.main() == 0
    assert no_settings_yet.read_bytes() == template.read_bytes()
    assert said in capsys.readouterr().out


def test_mira_init_speaks_the_language_of_your_settings(no_settings_yet, monkeypatch, capsys):
    no_settings_yet.parent.mkdir(parents=True)
    no_settings_yet.write_text('language = "es"\n', encoding="utf-8")
    monkeypatch.setattr(i18n, "system_language", lambda: "en")
    monkeypatch.setattr(sys, "argv", ["mira", "--init"])
    assert app.main() == 1
    assert "ya existe" in capsys.readouterr().out


def test_mira_help_speaks_the_language_of_your_settings(no_settings_yet, monkeypatch, capsys):
    no_settings_yet.parent.mkdir(parents=True)
    no_settings_yet.write_text('language = "es"\n', encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["mira", "--help"])
    monkeypatch.setenv("COLUMNS", "200")  # one line per option: nothing split by the terminal's width
    with pytest.raises(SystemExit):
        app.main()
    out = capsys.readouterr().out
    assert "Mira y haz clic" in out and "copia los ajustes de fábrica" in out


# -- texts in each language ---------------------------------------------------------------
def test_screens_are_named_in_each_language(spanish):
    assert [probar.nombre(s) for s in (MAIN, TALL, ABOVE)] == [
        "la pantalla principal (DISPLAY1)", "la pantalla vertical (DISPLAY3)", "la pantalla (DISPLAY2)"]
    i18n.use("en")
    assert [probar.nombre(s) for s in (MAIN, TALL, ABOVE)] == [
        "the main screen (DISPLAY1)", "the vertical screen (DISPLAY3)", "screen DISPLAY2"]


def test_the_guided_tests_lines_in_each_language(spanish):
    reach = {"screen": "DISPLAY2", "reached": 11, "total": 12, "error_px": 18.4}
    assert probar.alcance_linea(reach) == "   DISPLAY2  11 de 12 puntos, error típico 18 px"
    assert probar.visto_linea(MAIN, 0.95, 62.0) == ("   la pantalla principal (DISPLAY1): te vio el 95% del tiempo, "
                                                     "tu cabeza a 62 cm del rastreador")
    assert probar.BOTONES[0] == ("PRINCIPAL", "MAIN") and "anillo naranja" in probar.como_calibrar()
    i18n.use("en")
    assert probar.alcance_linea(reach) == "   DISPLAY2  11 of 12 dots, typical error 18 px"
    assert probar.visto_linea(MAIN, 0.95, None) == "   the main screen (DISPLAY1): it saw you 95% of the time"
    assert "amber ring" in probar.como_calibrar()


def test_the_edge_test_speaks_english_too():
    assert orillas.way(4, 31) == "31 px down and 4 px to the right" and orillas.way(1, -2) == "on the dot"
    assert orillas.way(-5, -9) == "9 px up and 5 px to the left"
    names = [name for name, _, _, _ in orillas.dots(ABOVE)]
    assert names[:2] == ["top left", "in the middle"] and len(set(names)) == len(names)
    measured = [("in the middle", None, 3, 4), ("top left", "top-left", 2, 30),
                ("top, near the left", "top-left", -4, 26), ("top, in the middle", "top", 0, 12),
                ("top right", "top-right", 5, 28),
                ("top, near the right", "top-right", 1, 22), ("bottom, in the middle", "bottom", 6, -5)]
    lines = orillas.summary(measured, 24)
    assert lines[0].startswith("In the middle your gaze landed 5 px off")
    assert 'In mira.toml that would be:  ring_zones = ["top-left", "top-right"]' in lines
    assert any(line.startswith("Top edge: all 5 dots landed lower, 24 px on average") for line in lines)
    assert any("No zone" in line for line in orillas.summary([("in the middle", None, 2, 2)], 24))


def test_calibration_says_why_a_dot_was_lost_in_each_language(spanish):
    assert calibrate._why_lost([], 0.0, 1.0, 0.0, elsewhere=False).startswith("PERDIDO: el rastreador vio tus ojos")
    i18n.use("en")
    assert calibrate._why_lost([], 0.0, 1.0, 0.0, elsewhere=True).startswith("LOST: your gaze held still")


def test_setup_mistakes_are_explained_in_spanish_too(spanish, tmp_path):
    assert "usa una lista de" in zones.problem("top", 160)
    assert "no hay una instalación de Freefall" in voice.problem(tmp_path)
    assert screens.pick_tracker_screen([MAIN, TALL], "display3", None)[1] == "DISPLAY3, según los ajustes"
    with pytest.raises(ValueError, match="no hay una pantalla llamada DISPLAY9"):
        screens.pick_tracker_screen([MAIN], "DISPLAY9", None)


def _status(**kw):
    seen = dict(gaze_on=True, gaze=SimpleNamespace(status="ok"), point=(10, 10), where="DISPLAY2", given_back=0,
                snapping=None, clicks=0, snapped=0, too_slow=0)
    seen.update(kw)
    return app.status_line(SimpleNamespace(**seen))


def test_the_status_line_in_each_language(spanish):
    assert _status(given_back=3) == "mirada en DISPLAY2; 3 teclas del teclado pasaron"
    assert _status(gaze=SimpleNamespace(status="reconnecting")) == "rastreador reconectando"
    i18n.use("en")
    assert _status(given_back=3) == "gaze on DISPLAY2; 3 keyboard keys passed through"
    assert _status(point=None) == "no gaze on any screen"
    assert _status(gaze_on=False) == "gaze off (its button turns it on again)"


def test_freefalls_question_box_in_english():
    prompt = "[confirm] press delete (deletes a file). Run it? [y/N] "
    assert freefall_voz.question_text(prompt) == "Freefall wants to do this:\n\npress delete (deletes a file).\n\n" \
                                                 "Shall I do it?"


def test_the_voice_tells_freefall_voz_mira_s_language(spanish):
    v = voice.Voice(r"C:\ff")
    assert v.command()[-2:] == ["--lang", "es"]


def test_freefall_voz_run_as_a_script_finds_its_texts():
    """Mira runs freefall_voz.py with Freefall's Python, as a script and not as part of the package."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    for lang, words in (("en", "Freefall by voice"), ("es", "Freefall por voz")):
        out = subprocess.run([sys.executable, str(ROOT / "mira" / "freefall_voz.py"), "--lang", lang, "--help"],
                             capture_output=True, text=True, encoding="utf-8", env=env, timeout=60, cwd=ROOT / "tests")
        assert out.returncode == 0, out.stderr
        assert words in out.stdout


def test_the_settings_named_on_the_command_line_choose_the_language_of_help(tmp_path, monkeypatch, capsys):
    from mira import app, paths
    mine = tmp_path / "mine.toml"
    mine.write_text('language = "es"\n', encoding="utf-8")
    assert paths.config_named(["--config", str(mine)]) == mine
    assert paths.config_named([f"--config={mine}"]) == mine
    assert paths.config_named(["--learn"]) == paths.config_file()
    monkeypatch.setattr("sys.argv", ["mira", "--config", str(mine), "--help"])
    with pytest.raises(SystemExit):
        app.main()
    assert "archivo de ajustes" in capsys.readouterr().out
