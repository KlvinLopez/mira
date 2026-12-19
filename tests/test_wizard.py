"""The setup wizard's logic, without windows: what a button sent, which buttons to write, the settings file."""

import tomllib

import pytest

from mira import app, i18n, keys, paths, screens, settings
from mira import setup as wizard

SHIFT, ALT, F5, TAB, PAGEDOWN, B = 0x10, 0x12, 0x74, 0x09, 0x22, 0x42


@pytest.fixture(autouse=True)
def spanish():
    i18n.use("es")
    yield
    i18n.use("es")


def test_a_press_is_named_the_way_mira_toml_writes_it():
    assert wizard.key_sent([(0.0, PAGEDOWN, False), (0.05, PAGEDOWN, True)]) == "PageDown"
    assert wizard.key_sent([(0.0, SHIFT, False), (0.01, F5, False), (0.02, F5, True), (0.03, SHIFT, True)]) == \
        "Shift+F5"
    assert wizard.key_sent([(0.0, ALT, False), (0.02, TAB, False), (1.5, TAB, True), (1.5, ALT, True)]) == "Alt+Tab"
    assert wizard.key_sent([(0.0, SHIFT, False), (0.9, B, False)]) == "B"  # too far apart: not one combination
    assert wizard.key_sent([(0.0, PAGEDOWN, True)]) is None  # only a release: nothing to name
    for name in ("PageDown", "PageUp", "B", "F5", "Tab", "VolumeUp", "VolumeDown", "Right", "Escape"):
        assert keys.name(keys.parse(name)) == name  # what the wizard writes, Mira reads back


def test_the_baseus_preset_gives_the_buttons_mira_was_tried_with():
    learned = {k: wizard.Learned(v.tap, v.hold) for k, v in wizard.BASEUS.items()}
    buttons = wizard.buttons_for(learned, wizard.default_actions(learned, has_voice=False))
    assert buttons == {"PageDown": "left_click", "B": "zoom", "PageUp": "right_click", "Shift+F5": "none",
                       "Tab": "gaze", "Alt+Tab": "none", "VolumeUp": "scroll_up", "VolumeDown": "scroll_down"}
    with_voice = wizard.buttons_for(learned, wizard.default_actions(learned, has_voice=True))
    assert with_voice["Alt+Tab"] == "voice"


def test_a_learned_presenter_with_two_buttons_maps_only_those():
    learned = {"main": wizard.Learned("Right"), "back": wizard.Learned("Left", "Left")}  # held: just repeats
    acts = wizard.default_actions(learned, has_voice=False)
    acts[("back", "tap")] = "zoom"
    assert wizard.buttons_for(learned, acts) == {"Right": "left_click", "Left": "zoom"}


def test_typing_keys_never_make_a_keyboard_the_presenter():
    assert wizard.typing_key(0x41) and wizard.typing_key(0x20) and wizard.typing_key(0x0D)
    assert not wizard.typing_key(PAGEDOWN) and not wizard.typing_key(F5) and not wizard.typing_key(0xAF)


def _screen(name, left, top, width=1920, height=1080, primary=False):
    return screens.Screen(f"\\\\.\\{name}", left, top, width, height, primary, "X", None)


def test_other_screens_are_described_by_where_they_sit():
    tracker = _screen("DISPLAY2", 0, -1080)
    assert wizard.side_of(_screen("DISPLAY1", 0, 0), tracker) == "abajo"
    assert wizard.side_of(_screen("DISPLAY3", 1920, -1368, 1080, 1920), tracker) == "a la derecha"
    i18n.use("en")
    assert wizard.side_of(_screen("DISPLAY0", -1920, -1080), tracker) == "to the left"


TEMPLATE = '''# comment kept
language = "auto"
tracker = "tobii"
screen = "auto"  # inline note goes with the old value
ring = "always"
lupa_zones = []
presenter = ""
# about buttons
[buttons]
#   PageDown = "left_click"
PageUp = "right_click"
'''


def test_render_puts_your_values_in_and_keeps_the_explanations():
    text = settings.render(TEMPLATE, {"language": "en", "screen": "DISPLAY2", "lupa_zones": ["top", "bottom"],
                                      "presenter": "VID_1EA7&PID_1066", "snap_px": 24},
                           {"PageDown": "left_click", "Shift+F5": "none"})
    cfg = tomllib.loads(text)
    assert cfg["language"] == "en" and cfg["screen"] == "DISPLAY2" and cfg["lupa_zones"] == ["top", "bottom"]
    assert cfg["snap_px"] == 24  # not in the template: written before [buttons]
    assert cfg["buttons"] == {"PageDown": "left_click", "Shift+F5": "none"}  # the template's PageUp is gone
    assert "# comment kept" in text and "# about buttons" in text and '"Shift+F5" = "none"' in text


def test_render_escapes_windows_paths():
    cfg = tomllib.loads(settings.render(TEMPLATE, {"freefall": r"C:\Users\ana\freefall"}, {}))
    assert cfg["freefall"] == r"C:\Users\ana\freefall"


def test_the_wizard_writes_settings_mira_accepts_in_both_languages(tmp_path):
    learned = {k: wizard.Learned(v.tap, v.hold) for k, v in wizard.BASEUS.items()}
    buttons = wizard.buttons_for(learned, wizard.default_actions(learned, has_voice=False))
    for lang in ("es", "en"):
        template = settings.template_for(lang).read_text(encoding="utf-8")
        values = {"language": lang, "tracker": "tobii", "screen": "auto", "presenter": wizard.BASEUS_ID,
                  "ring": "click", "snap_px": 24, "lupa_zones": wizard.EDGES, "freefall": ""}
        written, backup = settings.save(settings.render(template, values, buttons), tmp_path / lang / "mira.toml")
        assert backup is None
        cfg = app.load_config(written)
        assert cfg["presenter"] == wizard.BASEUS_ID and cfg["lupa_zones"] == wizard.EDGES
        assert cfg["buttons"][keys.parse("PageDown")] == "left_click"
        assert cfg["combos"][(app.MODIFIER_NAMES["shift"], keys.parse("F5"))] == "none"


def test_saving_keeps_the_earlier_file_and_refuses_a_broken_one(tmp_path):
    target = tmp_path / "mira.toml"
    target.write_text('ring = "click"\n', encoding="utf-8")
    written, backup = settings.save('ring = "always"\n', target)
    assert written == target and backup is not None and backup.read_text(encoding="utf-8") == 'ring = "click"\n'
    with pytest.raises(SystemExit):
        settings.save('ring = "sometimes"\n', target)
    assert target.read_text(encoding="utf-8") == 'ring = "always"\n'  # untouched
    assert not list(tmp_path.glob("*.new"))


def test_the_wizard_reads_your_language_when_it_opens_again(tmp_path, monkeypatch):
    mine = tmp_path / "mira.toml"
    mine.write_text('language = "en"\n', encoding="utf-8")
    monkeypatch.setattr(paths, "USER_CONFIG", mine)
    seen = {}
    monkeypatch.setattr(wizard, "Wizard", lambda lang: type("W", (), {"run": lambda self: seen.update(lang=lang)})())
    assert wizard.main([]) == 0 and seen == {"lang": "en"}
