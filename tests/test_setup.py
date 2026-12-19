"""Offline tests for what a newcomer meets first: the settings files, --init, --learn's sender, the optional voice."""

from pathlib import Path

import pytest

from mira import app, paths, voice

ROOT = Path(__file__).resolve().parent.parent


def test_the_default_settings_are_generic_and_click_nothing():
    cfg = app.load_config(paths.DEFAULT_CONFIG)
    assert cfg["tracker"] == "tobii" and cfg["screen"] == "auto"
    assert cfg["buttons"] == {} and cfg["combos"] == {}  # no button acts until you set your presenter's
    assert cfg["presenter"] == "" and cfg["freefall"] == ""  # no device of anyone's, no voice
    assert cfg["lupa_zones"] == [] and cfg["ring"] == "always"


def test_the_example_loads_and_maps_the_baseus_buttons():
    cfg = app.load_config(ROOT / "examples" / "tobii-et5-baseus.toml")
    assert cfg["presenter"] == "VID_1EA7&PID_1066" and cfg["freefall"] == ""
    assert set(cfg["buttons"].values()) >= {"left_click", "right_click", "zoom", "gaze"}


def test_your_settings_win_over_the_defaults_once_you_have_them(tmp_path, monkeypatch):
    mine = tmp_path / "mira.toml"
    monkeypatch.setattr(paths, "USER_CONFIG", mine)
    assert paths.config_file() == paths.DEFAULT_CONFIG
    mine.write_text('ring = "click"\n', encoding="utf-8")
    assert paths.config_file() == mine


def test_init_copies_the_defaults_or_an_example_and_never_overwrites(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(paths, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(paths, "USER_CONFIG", tmp_path / "cfg" / "mira.toml")
    assert app.init_config(ROOT / "examples" / "tobii-et5-baseus.toml") == 0
    assert "VID_1EA7" in paths.USER_CONFIG.read_text(encoding="utf-8")
    assert app.init_config(None) == 1  # already there: left as it is
    assert "VID_1EA7" in paths.USER_CONFIG.read_text(encoding="utf-8")
    assert "already exists" in capsys.readouterr().out


def test_init_refuses_a_file_with_a_mistake(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(paths, "USER_CONFIG", tmp_path / "cfg" / "mira.toml")
    bad = tmp_path / "bad.toml"
    bad.write_text('ring = "sometimes"\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="ring"):
        app.init_config(bad)
    assert not paths.USER_CONFIG.exists()


@pytest.mark.parametrize("text, what", [("freefall = 3\n", "freefall"), ("tracker = 1\n", "tracker")])
def test_wrong_types_are_named(tmp_path, text, what):
    p = tmp_path / "m.toml"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit, match=what):
        app.load_config(p)


def test_learn_shows_only_vendor_and_product_of_the_sender():
    device = r"\\?\HID#VID_1ea7&PID_1066&MI_00#7&1a2b3c4d&0&0000#{884b96c3-56ef-11d1-bc8c-00a0c91e6bf6}"
    assert app._vid_pid(device) == "VID_1EA7&PID_1066"  # what presenter = needs; the instance id stays off


def test_without_a_freefall_install_the_voice_button_does_nothing_but_say_so(monkeypatch):
    from tests_helpers import bare_app

    app_, lines = bare_app(monkeypatch)
    p = app.Press(0x09, "voice", False, 0.0)
    app_._act(p)
    assert any("set freefall in mira.toml" in line for line in lines)


def test_a_freefall_folder_without_freefall_is_reported(tmp_path):
    assert "no Freefall install" in voice.problem(tmp_path)
    scripts = tmp_path / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "python.exe").write_bytes(b"")
    (scripts / "freefall.exe").write_bytes(b"")
    assert voice.problem(tmp_path) is None


def test_a_voice_with_no_freefall_there_opens_nothing():
    opened = []
    v = voice.Voice("C:/nowhere", popen=lambda *a, **k: opened.append(a), tones=lambda *n: None)
    v.start()
    assert opened == [] and not v.on
