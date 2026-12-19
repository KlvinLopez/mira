"""Offline tests for Mira's decisions: no tracker, no screen, no input."""

import sys
import time
from pathlib import Path

import pytest

from mira import keys
from mira.screens import Screen, pick_tracker_screen
from mira.smooth import FixationFilter

LAPTOP = Screen(r"\\.\DISPLAY1", 0, 0, 1920, 1080, True, "AUO90B7", (380, 220))
TOP = Screen(r"\\.\DISPLAY2", 0, -1080, 1920, 1080, False, "LEN61A6", (530, 300))
SIDE = Screen(r"\\.\DISPLAY3", 1920, -1368, 1080, 1920, False, "LEN61A6", (300, 530))
ALL = [LAPTOP, TOP, SIDE]


def test_gaze_maps_into_the_screen_and_stays_on_it():
    assert TOP.to_pixels(0.0, 0.0) == (0, -1080)
    assert TOP.to_pixels(1.0, 1.0) == (1919, -1)
    assert SIDE.to_pixels(0.5, 0.5) == (2460, -408)
    assert TOP.to_pixels(1.3, -0.2) == (1919, -1080)  # past the edge is held at the edge


def test_tracker_screen_follows_tobii_display_area():
    assert pick_tracker_screen(ALL, "auto", (527, 296))[0] is TOP
    assert pick_tracker_screen(ALL, "auto", (296, 527))[0] is SIDE
    assert pick_tracker_screen(ALL, "auto", (382, 215))[0] is LAPTOP


def test_named_screen_wins_and_unset_tobii_asks_for_one():
    assert pick_tracker_screen(ALL, "display3", None)[0] is SIDE
    with pytest.raises(ValueError, match="Tobii Experience"):
        pick_tracker_screen(ALL, "auto", None)
    with pytest.raises(ValueError, match="no screen named"):
        pick_tracker_screen(ALL, "DISPLAY9", None)


def _feed(f, start, seconds, xy, hz=33):
    t = start
    while t < start + seconds:
        f.feed(t, xy(t) if callable(xy) else xy)
        t += 1 / hz
    return t


def test_ring_stays_still_through_jitter():
    f = FixationFilter(radius_px=50, settle_s=0.08)
    jitter = [(500, 500), (520, 490), (488, 512), (509, 497)]
    t = 0.0
    for i in range(40):
        f.feed(t, jitter[i % 4])
        t += 1 / 33
    x, y = f.current(t)
    assert abs(x - 504) < 8 and abs(y - 500) < 8


def test_blink_does_not_move_the_ring():
    f = FixationFilter(radius_px=50, settle_s=0.08, hold_s=0.5)
    t = _feed(f, 0.0, 1.0, (800, 400))
    t = _feed(f, t, 0.06, (800, 520))  # the eyelid closing drags the gaze down...
    t = _feed(f, t, 0.2, None)  # ...then the eye is gone
    assert f.current(t) == (800, 400)  # held where it was
    t = _feed(f, t, 0.04, (800, 470))  # opening again
    t = _feed(f, t, 0.5, (802, 401))
    x, y = f.current(t)
    assert abs(x - 801) < 3 and abs(y - 400) < 3


def test_ring_follows_a_real_look_elsewhere_and_hides_when_the_eyes_are_gone():
    f = FixationFilter(radius_px=50, settle_s=0.08, hold_s=0.5)
    t = _feed(f, 0.0, 0.5, (300, 300))
    t = _feed(f, t, 0.05, (1200, 700))  # one glance: not yet
    assert f.current(t) == (300, 300)
    t = _feed(f, t, 0.1, (1200, 700))  # it stays there: moves
    assert f.current(t) == (1200, 700)
    t = _feed(f, t, 0.6, None)  # longer than a blink
    assert f.current(t) is None


def test_key_names():
    assert keys.parse("PageDown") == 0x22
    assert keys.parse("pagedown") == 0x22
    assert keys.parse("F5") == 0x74
    assert keys.parse("0xAF") == 0xAF
    assert keys.name(0xAE) == "VolumeDown"
    with pytest.raises(ValueError):
        keys.parse("NotAKey")


def test_homography_recovers_a_tilted_screen_and_guesses_honestly():
    from mira import homography

    truth = [[1500.0, 120.0, 300.0], [-80.0, 1700.0, -900.0], [0.15, -0.05, 1.0]]
    src = [(1.05 + 0.25 * i, -0.3 + 0.6 * j) for i in range(3) for j in range(3)]
    dst = [homography.apply(truth, x, y) for x, y in src]
    h = homography.fit(src, dst)
    assert max(homography.residuals(h, src, dst)) < 1e-6
    assert max(homography.leave_one_out(src, dst)) < 1e-6
    noisy = [(u + (7 if i % 2 else -7), v) for i, (u, v) in enumerate(dst)]
    assert max(homography.leave_one_out(src, noisy)) > 1  # noise shows up as error, not hidden
    with pytest.raises(ValueError):
        homography.fit(src[:3], dst[:3])


# -- other screens -----------------------------------------------------------
def _side_map():
    """A made-up map: gaze 1.05..1.65 across, -0.5..1.5 down (tracker units) covers the side screen."""
    from mira import homography

    src = [(1.05 + 0.6 * i / 2, -0.5 + 2.0 * j / 2) for i in range(3) for j in range(3)]
    dst = [(SIDE.left + (x - 1.05) / 0.6 * (SIDE.width - 1), SIDE.top + (y + 0.5) / 2.0 * (SIDE.height - 1)) for x, y in src]
    return homography.fit(src, dst)


def test_gaze_goes_to_the_screen_it_falls_on():
    from mira import extend

    ext = [extend.Extension(SIDE, _side_map(), 30.0, 9, "2026-12-17")]
    assert extend.locate(0.5, 0.5, TOP, ext, 0.04)[0] is TOP
    assert extend.locate(1.02, 0.5, TOP, ext, 0.04)[0] is TOP  # just past the edge: still the tracker's screen
    on, x, y = extend.locate(1.35, 0.5, TOP, ext, 0.04)
    assert on is SIDE and abs(x - 2459) <= 1 and abs(y - (-408)) <= 1
    assert extend.locate(3.0, 0.5, TOP, ext, 0.04) is None  # far past every screen
    assert extend.locate(0.5, 1.6, TOP, ext, 0.04) is None  # below: nothing mapped there


def test_maps_are_saved_and_dropped_when_the_screen_moves(tmp_path):
    import dataclasses

    from mira import extend

    store = tmp_path / "screens.toml"
    extend.save(extend.Extension(SIDE, _side_map(), 31.4, 9, "2026-12-17"), store)
    extend.save(extend.Extension(LAPTOP, _side_map(), 50.0, 7, "2026-12-17"), store)
    loaded, notes = extend.load(ALL, store)
    assert {e.screen.device for e in loaded} == {SIDE.device, LAPTOP.device} and not notes
    side = next(e for e in loaded if e.screen is SIDE)
    assert side.error_px == 31.4 and side.points == 9
    assert all(abs(a - b) < 1e-9 for ra, rb in zip(side.h, _side_map()) for a, b in zip(ra, rb))

    moved = dataclasses.replace(SIDE, top=-1000)
    loaded, notes = extend.load([LAPTOP, TOP, moved], store)
    assert [e.screen.device for e in loaded] == [LAPTOP.device] and "DISPLAY3" in notes[0]


# -- presenter or keyboard ---------------------------------------------------
class _NoGaze:
    status = "ok"

    def __init__(self):
        self.paused = []

    def pause(self, paused):
        self.paused.append(paused)

    def latest(self):
        return None

    def since(self, t):
        return []


def _app(monkeypatch):
    """A Mira with no windows, hook or tracker: only its decisions, with the input it would send recorded."""
    from mira import app as core
    from mira import win

    sent = []
    monkeypatch.setattr(win, "button", lambda which, down: sent.append(("button", which, down)))
    monkeypatch.setattr(win, "tap_key", lambda vk, extended=False: sent.append(("key", vk, extended)))
    monkeypatch.setattr(win, "move_pointer", lambda x, y: sent.append(("move", x, y)))
    monkeypatch.setattr(win, "scroll", lambda notches: sent.append(("scroll", notches)))
    monkeypatch.setattr(win, "_send", lambda *inputs: sent.append(
        ("send", [(i.u.ki.wVk, "up" if i.u.ki.dwFlags & win.KEYEVENTF_KEYUP else "down") for i in inputs])))
    app = core.Mira.__new__(core.Mira)
    app.gaze, app.screen, app.extensions, app.ring = _NoGaze(), TOP, [], None
    app.filter, app.screens, app.start = FixationFilter(), [TOP], None
    app._seen_until = app._last_sample = time.monotonic()
    app.ring_mode, app.presenter, app.presses = "off", "VID_1EA7&PID_1066", {}
    app.point, app.where, app.given_back = (100, -500), "DISPLAY2", 0
    app.voice, app.mapping, app.raw = None, {}, _FakeRaw()
    app._flash_at, app._flash_until = None, 0.0
    app.snapping, app.clicks, app.snapped, app.too_slow = None, 0, 0, 0
    app.combos, app.gaze_on, app._modifiers_down = {}, True, {}
    app.log = core.ButtonLog(None)
    return app, sent


class _FakeRaw:
    """The presenter's volume reports, as rawkeys.RawKeys would have read them."""

    def __init__(self, presenter_volume=False, held=False):
        self.presenter_volume, self.held = presenter_volume, held
        self.consumer = {}  # device -> its last volume report

    def consumer_from(self, ids, since):
        return self.presenter_volume

    def consumer_held(self, ids):
        return self.held


class _FakeRing:
    def __init__(self):
        self.shown = []

    def show_at(self, x, y, aiming=False):
        self.shown.append((x, y))

    def hide(self):
        self.shown.append(None)

    def set_listening(self, on):
        pass


def _released(app, vk, action, extended=False):
    from mira import app as core

    app.presses[vk] = core.Press(vk, action, extended, time.monotonic(), released_at=time.monotonic())


PRESENTER_PATH = r"\\?\HID#VID_1EA7&PID_1066&MI_00#8&2b1f&0&0000#{884b96c3-56ef-11d1-bc8c-00a0c91405dd}"
LAPTOP_KEYBOARD = r"\\?\ACPI#MSF0001#4&1f0f&0#{884b96c3-56ef-11d1-bc8c-00a0c91405dd}"


def test_presenter_key_clicks_where_you_look(monkeypatch):
    app, sent = _app(monkeypatch)
    _released(app, 0x22, "left_click", extended=True)
    app.on_raw(0x22, True, PRESENTER_PATH)
    assert sent == [("move", 100, -500), ("button", "left", True), ("button", "left", False)]
    assert not app.presses and app.given_back == 0


def test_same_key_from_the_keyboard_is_typed_back(monkeypatch):
    app, sent = _app(monkeypatch)
    _released(app, 0x09, "windows")
    app.on_raw(0x09, False, LAPTOP_KEYBOARD)  # a press report changes nothing
    assert sent == []
    app.on_raw(0x09, True, LAPTOP_KEYBOARD)
    assert sent == [("key", 0x09, False)] and app.given_back == 1


def test_key_with_no_device_named_is_typed_back_not_lost(monkeypatch):
    from mira import app as core

    app, sent = _app(monkeypatch)
    _released(app, 0x22, "left_click", extended=True)
    app.presses[0x22].released_at = time.monotonic() - core.NO_DEVICE_S - 0.1
    app.tick()
    assert sent == [("key", 0x22, True)] and not app.presses


# -- calibration -------------------------------------------------------------
class _FakeTracker:
    """Gives, for the dot on screen, what a real tracker would: a known map from pixels to its units,
    a little noise, and nothing at all where it loses the eyes (past 2.0 in its units). Its own clock
    runs only when calibrate waits, so a calibration takes no real time."""

    def __init__(self, pixels_to_tracker, noise=0.002):
        import random

        self.inv, self.noise, self.rng = pixels_to_tracker, noise, random.Random(7)
        self.target, self.now = (0, 0), 0.0

    def since(self, t):
        from mira import homography

        gx, gy = homography.apply(self.inv, *self.target)
        out, tt = [], t + 1 / 33
        while tt <= self.now:
            jitter = (self.rng.uniform(-self.noise, self.noise), self.rng.uniform(-self.noise, self.noise))
            out.append((tt, None if gx > 2.0 else (gx + jitter[0], gy + jitter[1])))
            tt += 1 / 33
        return out

    def head(self, max_age_s=0.25):
        return None


def _calibration(pixel_corners, tracker_corners, monkeypatch):
    """calibrate, with its dots made invisible and time taken from a fake tracker set up from 4 corners."""
    from mira import calibrate
    from mira import homography

    tracker = _FakeTracker(homography.fit(pixel_corners, tracker_corners))

    class _Dot:
        def __init__(self, *a, **k):
            pass

        def show_at(self, x, y, aiming=False):
            tracker.target = (x, y)

        def show(self, text=""):
            pass

        def set_progress(self, p):
            pass

        def finish(self):
            pass

        def close(self):
            pass

    def wait(seconds):
        tracker.now += seconds

    monkeypatch.setattr(calibrate.win, "Target", _Dot)
    monkeypatch.setattr(calibrate.win, "Curtain", _Dot)
    monkeypatch.setattr(calibrate, "pump", wait)
    monkeypatch.setattr(calibrate, "clock", lambda: tracker.now)
    return calibrate, tracker


SIDE_CORNERS = [(1920, -1368), (2999, -1368), (1920, 551), (2999, 551)]
TOP_CORNERS = [(0, -1080), (1919, -1080), (0, -1), (1919, -1)]


def test_calibration_recovers_a_screen_map(monkeypatch):
    from mira import homography

    calibrate, tracker = _calibration(SIDE_CORNERS, [(1.05, -0.5), (1.65, -0.5), (1.05, 1.5), (1.65, 1.5)], monkeypatch)
    ext = calibrate.map_screen(tracker, TOP, SIDE, lambda line: None)
    assert ext is not None and ext.points == 12 and ext.error_px < 15
    u, v = homography.apply(ext.h, 1.35, 0.5)  # the middle of the side screen
    assert abs(u - 2459) < 15 and abs(v - (-408)) < 15


def test_calibration_says_when_the_tracker_loses_you(monkeypatch):
    calibrate, tracker = _calibration(SIDE_CORNERS, [(1.5, -0.5), (3.5, -0.5), (1.5, 1.5), (3.5, 1.5)], monkeypatch)
    lines = []
    assert calibrate.map_screen(tracker, TOP, SIDE, lines.append) is None
    assert sum("LOST" in line for line in lines) >= 8 and "No map saved" in lines[-1]
    assert "x x" in "\n".join(lines)  # the reach drawing shows the lost side
    assert any("saw your eyes only 0%" in line for line in lines)  # and says why


def test_tracker_screen_gets_a_correction_only_when_tobii_is_off(monkeypatch):
    # Tobii off by a shift and a stretch: Mira's correction removes it.
    off = [(0.03, 0.02), (1.05, 0.0), (0.0, 1.06), (1.04, 1.05)]
    calibrate, tracker = _calibration(TOP_CORNERS, off, monkeypatch)
    lines = []
    fix = calibrate.correct_tracker_screen(tracker, TOP, lines.append)
    assert fix is not None and fix.screen is TOP and fix.error_px < 10
    # Tobii already right: nothing to correct.
    calibrate, tracker = _calibration(TOP_CORNERS, [(0, 0), (1, 0), (0, 1), (1, 1)], monkeypatch)
    lines = []
    assert calibrate.correct_tracker_screen(tracker, TOP, lines.append) is None
    assert "keeps Tobii's own calibration" in lines[-1]


def test_a_correction_applies_on_the_tracker_screen_and_can_be_forgotten(tmp_path):
    from mira import extend
    from mira import homography

    shift = homography.fit([(0, 0), (1, 0), (0, 1), (1, 1)], [(100, -1080), (1919, -1080), (100, -1), (1919, -1)])
    fix = extend.Extension(TOP, shift, 12.0, 12, "2026-12-18")
    assert extend.locate(0.0, 0.5, TOP, [fix], 0.04)[1] == 100  # corrected, not Tobii's 0
    store = tmp_path / "screens.toml"
    extend.save(fix, store)
    extend.save(extend.Extension(SIDE, _side_map(), 30.0, 9, "2026-12-18"), store)
    assert extend.forget(TOP.device, store) and not extend.forget(TOP.device, store)
    assert [e.screen.device for e in extend.load(ALL, store)[0]] == [SIDE.device]


def test_affine_map_is_exact_on_affine_data_and_usable_for_honest_error():
    from mira import homography

    truth = [[1200.0, 80.0, -40.0], [30.0, 1500.0, 700.0], [0.0, 0.0, 1.0]]
    src = [(0.1 * i, 1.1 + 0.2 * j) for i in range(4) for j in range(3)]
    dst = [homography.apply(truth, x, y) for x, y in src]
    h = homography.fit_affine(src, dst)
    assert max(homography.residuals(h, src, dst)) < 1e-6
    assert max(homography.leave_one_out(src, dst, homography.fit_affine)) < 1e-6


def test_the_ring_fills_while_the_gaze_holds_and_a_blink_does_not_empty_it():
    from mira import calibrate

    t = [i / 33 for i in range(60)]  # 1.8 s
    still = [(ti, (0.5 + 0.003 * (i % 3), 0.5)) for i, ti in enumerate(t)]
    run = calibrate.steady_run(still, t[-1])
    assert calibrate.hold_progress(run, None, None)[0] == 1.0
    # a blink of 0.2 s in the middle: the hold goes on through it
    blink = [(ti, None if 0.6 <= ti < 0.8 else xy) for ti, xy in still]
    run = calibrate.steady_run(blink, t[-1])
    assert run[0][0] < 0.1 and calibrate.hold_progress(run, None, None)[0] == 1.0
    # the eyes jump to another place: the hold starts over from there
    moved = [(ti, xy if ti < 1.2 else (0.7, 0.5)) for ti, xy in still]
    run = calibrate.steady_run(moved, t[-1])
    assert run[0][0] >= 1.2 and calibrate.hold_progress(run, None, None)[0] < 0.6
    # still on the previous dot: refused, however long
    p, refused = calibrate.hold_progress(calibrate.steady_run(still, t[-1]), (0.5, 0.5), None)
    assert p == 0.0 and refused


def test_maps_are_dropped_when_the_tobii_moves_to_another_screen(tmp_path):
    from mira import extend

    store = tmp_path / "screens.toml"
    extend.save(extend.Extension(SIDE, _side_map(), 30.0, 9, "2026-12-18", TOP.device), store)
    extend.save(extend.Extension(LAPTOP, _side_map(), 40.0, 9, "2026-12-18"), store)  # older map: no tracker saved
    loaded, notes = extend.load(ALL, store, place=extend.placement(TOP))
    assert {e.screen.device for e in loaded} == {SIDE.device, LAPTOP.device}
    side_free = extend.placement(SIDE, free=True)  # the Tobii now turned on the side screen
    loaded, notes = extend.load(ALL, store, place=side_free)
    assert [e.screen.device for e in loaded] == [LAPTOP.device]
    assert any("mapped only with the Tobii on" in n for n in notes)
    # maps for the new place sit beside the old ones: moving the Tobii back needs no new calibration
    extend.save(extend.Extension(SIDE, _side_map(), 25.0, 12, "2026-12-18", side_free), store)
    assert [e.error_px for e in extend.load(ALL, store, place=side_free)[0] if e.screen is SIDE] == [25.0]
    assert [e.error_px for e in extend.load(ALL, store, place=extend.placement(TOP))[0] if e.screen is SIDE] == [30.0]


def test_free_tobii_place_uses_maps_for_every_screen_its_own_included():
    from mira import extend
    from mira import homography

    # The Tobii turned on its side: its 0..1 plane is rotated over the side screen.
    turned = homography.fit([(0, 0), (1, 0), (0, 1), (1, 1)], [(2999, -1368), (2999, 551), (1920, -1368), (1920, 551)])
    maps = [extend.Extension(SIDE, turned, 20.0, 12, "2026-12-18", extend.placement(SIDE, True))]
    spot = extend.locate(0.5, 0.5, SIDE, maps, 0.04, free=True)
    assert spot is not None and spot[0] is SIDE and abs(spot[1] - 2460) < 2 and abs(spot[2] - (-408)) < 2
    # without a map, free places nothing; not free, Tobii's own 0..1 is trusted
    assert extend.locate(0.5, 0.5, SIDE, [], 0.04, free=True) is None
    assert extend.locate(0.0, 0.0, SIDE, [], 0.04)[1:] == SIDE.to_pixels(0.0, 0.0)


# -- Freefall's voice (optional) on a button --------------------------------------
class _Proc:
    def __init__(self, pid=4242):
        self.pid, self.code = pid, None

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        self.code = 1 if self.code is None else self.code
        return self.code


def _voice(**kw):
    from mira import voice

    calls = []

    def popen(cmd, **opts):
        calls.append(("open", cmd, opts["creationflags"]))
        return _Proc()

    v = voice.Voice(r"C:\ff", popen=popen, kill=lambda pid: calls.append(("kill", pid)),
                    release=lambda: calls.append(("release",)), tones=lambda *notes: None, check=lambda folder: None,
                    **kw)
    return v, calls


def test_home_button_turns_the_voice_on_then_off_and_lets_go_of_held_keys():
    import subprocess

    v, calls = _voice(local=True)
    v._toggle()
    assert v.on
    _, cmd, flags = calls[0]
    assert cmd[0] == r"C:\ff\.venv\Scripts\python.exe"  # Freefall's own Python, not Mira's
    assert cmd[1].endswith("freefall_voz.py")
    assert cmd[2:] == ["--oculto", "--freefall", r"C:\ff", "--local", "--lang", "en"]  # it speaks Mira's language
    assert flags == subprocess.CREATE_NO_WINDOW  # nothing on screen
    v._toggle()
    assert not v.on and calls[1:] == [("kill", 4242), ("release",)]


def test_freefall_ended_elsewhere_turns_the_voice_off():
    v, calls = _voice()
    v.start()
    v.proc.code = 0  # ended from Task Manager
    assert not v.on
    v._toggle()  # the next press opens it again
    assert v.on and [c[0] for c in calls] == ["open", "open"]
    assert "--local" not in calls[0][1]


def test_a_press_while_the_voice_opens_or_closes_is_ignored():
    v, calls = _voice()
    v._busy.acquire()
    v._toggle()
    assert calls == [] and not v.on


def test_presenter_home_button_toggles_the_voice(monkeypatch):
    app, sent = _app(monkeypatch)
    toggles = []
    app.voice = type("FakeVoice", (), {"toggle": lambda self: toggles.append(1)})()
    _released(app, 0x09, "voice")
    app.on_raw(0x09, True, PRESENTER_PATH)
    assert toggles == [1] and sent == [] and not app.presses


def test_config_takes_the_voice_button_and_checks_the_model(tmp_path):
    from mira import app as core

    p = tmp_path / "m.toml"
    p.write_text('voice = "local"\n[buttons]\nTab = "voice"\n', encoding="utf-8")
    cfg = core.load_config(p)
    assert cfg["voice"] == "local" and cfg["buttons"] == {0x09: "voice"}
    p.write_text("[buttons]\n", encoding="utf-8")
    assert core.load_config(p)["voice"] == "cloud"
    p.write_text('voice = "gpu"\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="voice"):
        core.load_config(p)


def test_keys_and_buttons_left_down_are_let_go(monkeypatch):
    from mira import win

    sent = []
    monkeypatch.setattr(win, "_send", lambda *inputs: sent.extend(inputs))
    assert win.release_held(is_down=lambda vk: vk in (0x01, 0xA0, 0x25)) == [0x01, 0x25, 0xA0]
    assert sent[0].type == win.INPUT_MOUSE and sent[0].u.mi.dwFlags == win.MOUSEEVENTF_LEFTUP
    assert sent[1].u.ki.wVk == 0x25 and sent[1].u.ki.dwFlags == win.KEYEVENTF_KEYUP | win.KEYEVENTF_EXTENDEDKEY
    assert sent[2].u.ki.wVk == 0xA0 and sent[2].u.ki.dwFlags == win.KEYEVENTF_KEYUP
    sent.clear()
    assert win.release_held(is_down=lambda vk: False) == [] and sent == []


# -- the ring, volume keys and typing order -------------------------------------
B, O, TAB, VOL_UP = 0x42, 0x4F, 0x09, 0xAF


def test_typing_a_mapped_letter_then_another_keeps_the_order(monkeypatch):
    app, sent = _app(monkeypatch)
    app.mapping = {B: "ring"}
    assert app._on_key(B, True, False)  # held back: maybe the presenter
    assert app._on_key(O, True, False)  # a second key down: a keyboard; B goes first, then O
    assert sent == [("send", [(B, "down"), (O, "down")])]
    assert not app._on_key(B, False, False) and not app.presses  # its release passes
    assert app.ring_mode == "off"  # no action ran


def test_a_mapped_key_held_on_the_keyboard_is_typed_and_repeats(monkeypatch):
    app, sent = _app(monkeypatch)
    app.mapping = {TAB: "voice"}
    assert app._on_key(TAB, True, False)
    app.presses[TAB].t_down -= 0.06  # held longer than the presenter ever does
    app._decide_keys(time.monotonic())
    assert sent == [("send", [(TAB, "down")])]
    assert not app._on_key(TAB, True, False)  # its repeats pass
    assert not app._on_key(TAB, False, False) and not app.presses


def test_holding_the_main_button_hides_the_ring_and_a_click_then_shows_where_it_landed(monkeypatch):
    from mira import app as core

    app, sent = _app(monkeypatch)
    app.ring, app.ring_mode = _FakeRing(), "always"
    _released(app, B, "ring")
    app.on_raw(B, True, PRESENTER_PATH)  # the presenter's long press of the main button
    assert app.ring_mode == "click"
    app.ring.shown.clear()
    app._flash_until = 0.0
    app.tick()  # no gaze: nothing to show
    assert app.ring.shown == [None]
    app.point = (100, -500)  # looking there as the click comes
    _released(app, 0x22, "left_click", extended=True)
    app.on_raw(0x22, True, PRESENTER_PATH)
    assert ("button", "left", True) in sent
    app.tick()  # the gaze is gone again, but the click's spot shows
    assert app.ring.shown[-1] == (100, -500)
    app._flash_until = time.monotonic() - core.FLASH_S
    app.tick()
    assert app.ring.shown[-1] is None
    _released(app, B, "ring")
    app.on_raw(B, True, PRESENTER_PATH)
    assert app.ring_mode == "always"


def test_presenter_volume_keys_scroll_and_keep_scrolling_while_held(monkeypatch):
    from mira import win

    app, sent = _app(monkeypatch)
    monkeypatch.setattr(win, "wheel", lambda delta: sent.append(("wheel", delta)))
    app.mapping, app.raw = {VOL_UP: "scroll_up"}, _FakeRaw(presenter_volume=True, held=True)
    assert app._on_key(VOL_UP, True, False)
    app.on_raw(VOL_UP, False, "")  # no device named: decided from the consumer reports
    now = time.monotonic()
    app._decide_keys(now)
    assert sent == [("move", 100, -500), ("wheel", 360)]  # a tap: 3 notches of what you look at
    for i in range(1, 40):  # still held: it keeps scrolling, in small smooth steps
        app._volume_tick(now + 0.03 * i)
    held = sent[2:]
    assert held and all(kind == "wheel" and 0 < d < 120 for kind, d in held)
    assert app._on_key(VOL_UP, True, False)  # its repeats stay held back
    assert not app._on_key(VOL_UP, False, False)
    app._decide_keys(now + 1.2)
    app.raw.held = False  # let go
    app._volume_tick(now + 1.23)
    app._volume_tick(now + 1.26)
    assert not app.presses and sent[2:] == held


def test_the_laptops_volume_keys_stay_volume_keys(monkeypatch):
    from mira import app as core

    app, sent = _app(monkeypatch)
    app.mapping, app.raw = {VOL_UP: "scroll_up"}, _FakeRaw(presenter_volume=False)
    app._on_key(VOL_UP, True, False)
    app._on_key(VOL_UP, False, False)
    app.on_raw(VOL_UP, True, "")
    app._decide_keys(time.monotonic())
    assert sent == []  # still waiting for a presenter report
    app.presses[VOL_UP].t_down -= core.CONSUMER_WAIT_S + 0.01
    app._decide_keys(time.monotonic())
    assert sent == [("key", VOL_UP, False)] and not app.presses


def test_consumer_reports_tell_the_presenters_volume_keys_apart():
    from mira import rawkeys

    raw = rawkeys.RawKeys.__new__(rawkeys.RawKeys)
    raw.consumer = {}
    raw.on_consumer(PRESENTER_PATH, True, now=10.0)
    raw.on_consumer(LAPTOP_KEYBOARD, True, now=20.0)
    assert raw.consumer_from("VID_1EA7&PID_1066", since=9.8) and raw.consumer_held("VID_1EA7&PID_1066")
    raw.on_consumer(PRESENTER_PATH, False, now=10.2)  # let go
    assert not raw.consumer_held("VID_1EA7&PID_1066")
    assert raw.consumer_from("VID_1EA7&PID_1066", since=9.8)
    assert not raw.consumer_from("VID_1EA7&PID_1066", since=10.5)  # the laptop's later press is not it


def test_config_checks_the_ring_mode(tmp_path):
    from mira import app as core

    p = tmp_path / "m.toml"
    p.write_text('ring = "click"\n[buttons]\nB = "ring"\nVolumeUp = "scroll_up"\n', encoding="utf-8")
    cfg = core.load_config(p)
    assert cfg["ring"] == "click" and cfg["buttons"] == {B: "ring", VOL_UP: "scroll_up"}
    p.write_text('ring = "sometimes"\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="ring"):
        core.load_config(p)


# -- the home button: gaze on a tap, voice on a long press (Alt+Tab) -----------
ALT_KEY, TAB_KEY = 0xA4, 0x09


def test_a_tap_on_home_turns_your_gaze_off_and_on(monkeypatch):
    from mira import voice

    tones = []
    monkeypatch.setattr(voice, "_tones", lambda *notes: tones.append(notes[-1][0]))
    app, sent = _app(monkeypatch)
    app.ring = _FakeRing()
    _released(app, TAB_KEY, "gaze")
    app.on_raw(TAB_KEY, True, PRESENTER_PATH)
    assert not app.gaze_on and app.gaze.paused == [True] and tones == [440]  # falling: off
    app.tick()
    assert app.point is None and app.ring.shown[-1] is None  # no ring
    _released(app, 0x22, "left_click", extended=True)
    app.on_raw(0x22, True, PRESENTER_PATH)
    assert not [s for s in sent if s[0] == "move"] and ("button", "left", True) in sent  # clicks where the pointer is
    _released(app, TAB_KEY, "gaze")
    app.on_raw(TAB_KEY, True, PRESENTER_PATH)
    assert app.gaze_on and app.gaze.paused == [True, False] and tones == [440, 660]


def test_a_long_press_on_home_sends_alt_tab_and_turns_the_voice_on(monkeypatch):
    app, sent = _app(monkeypatch)
    toggles = []
    app.voice = type("FakeVoice", (), {"toggle": lambda self: toggles.append(1)})()
    app.mapping, app.combos = {TAB_KEY: "gaze"}, {(0x12, TAB_KEY): "voice"}
    assert not app._on_key(ALT_KEY, True, False)  # Alt passes...
    assert app._on_key(TAB_KEY, True, False)  # ...but Tab right after it is held back
    assert sent == [("send", [(0xE8, "down"), (0xE8, "up")])]  # so letting go of Alt opens no menu
    assert not app._on_key(TAB_KEY, False, False)
    assert not app._on_key(ALT_KEY, False, False)
    app.on_raw(TAB_KEY, True, PRESENTER_PATH)
    assert toggles == [1] and app.gaze_on and not app.presses


def test_alt_tab_on_the_keyboard_still_switches_windows(monkeypatch):
    app, sent = _app(monkeypatch)
    app.mapping, app.combos = {TAB_KEY: "gaze"}, {(0x12, TAB_KEY): "voice"}
    monkeypatch.setattr(core_module(), "_modifier_held", lambda: True)
    app._on_key(ALT_KEY, True, False)
    app._modifiers_down[0x12] -= 0.3  # you hold Alt, then press Tab
    assert not app._on_key(TAB_KEY, True, False) and not app.presses and sent == []


def test_the_hook_looks_at_volume_keys_windows_types_but_not_at_mira_s_own():
    from mira import app as core
    from mira import win

    def key(vk, injected, tag=0):
        return core.KBDLLHOOKSTRUCT(vk, 0, core.LLKHF_INJECTED if injected else 0, 0, tag)

    assert core.takes(key(0x22, injected=False))
    assert not core.takes(key(0x22, injected=True))  # a program typing PageDown passes
    assert core.takes(key(VOL_UP, injected=True))  # the presenter's volume key, typed by Windows
    assert not core.takes(key(VOL_UP, injected=True, tag=win.MIRA_TAG))  # one Mira gave back


def test_config_reads_combinations(tmp_path):
    from mira import app as core

    p = tmp_path / "m.toml"
    p.write_text('[buttons]\nTab = "gaze"\n"Alt+Tab" = "voice"\n"Shift+F5" = "ring"\n', encoding="utf-8")
    cfg = core.load_config(p)
    assert cfg["buttons"] == {TAB_KEY: "gaze"} and cfg["combos"] == {(0x12, TAB_KEY): "voice", (0x10, 0x74): "ring"}
    p.write_text('[buttons]\n"Hyper+Tab" = "voice"\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="combination"):
        core.load_config(p)


def test_starting_mira_closes_the_ones_already_running():
    from mira import app as core

    rows = [(10, 1, r'C:\WINDOWS\system32\cmd.exe /c ""C:\x\mira\mira.cmd" "'),
            (11, 10, r"C:\x\mira\.venv\Scripts\python.exe -m mira"),
            (12, 11, r"C:\Python\python.exe -m mira"),
            (20, 1, r"cmd.exe /c C:\x\mira\mira.cmd"), (21, 20, r"python.exe C:\x\mira\app.py"),
            (22, 21, "python.exe -m mira"),  # this one
            (30, 1, "python.exe -m mira --learn"), (31, 1, "python.exe -m mira.probar"),
            (32, 1, "python.exe -m mira --extend DISPLAY2"), (40, 1, "python.exe -m miracle"),
            (41, 1, r"C:\x\Scripts\mira.exe"), (42, 41, r"python.exe C:\x\Scripts\mira.exe"),
            (50, 1, None)]
    assert core.older_miras(rows, me=22) == [10, 41]  # the other windows and all they started


def test_the_tobii_source_pauses_on_its_own_thread():
    from mira import tobii

    calls = []

    class Dll:
        def __getattr__(self, name):
            return lambda *a: calls.append(name) or 0

    g = tobii.TobiiGaze()
    g._dll, g._device, g.has_head_pose = Dll(), 1, True
    g.sample(0.5, 0.5)
    g.pause(True)
    assert calls == []  # nothing until the tracker thread gets to it
    g.sample(0.4, 0.4)
    assert g.since(0) == [(g.since(0)[0][0], (0.5, 0.5))]  # but no new gaze is kept from now on
    g._apply_pause()
    assert calls == ["tobii_gaze_point_unsubscribe", "tobii_head_pose_unsubscribe"] and g.status == "paused"
    assert g.since(0) == [] and g.latest() is None  # what was kept is dropped too
    g._apply_pause()
    assert len(calls) == 2
    g.pause(False)
    g._apply_pause()
    assert calls[2:] == ["tobii_gaze_point_subscribe", "tobii_head_pose_subscribe"] and g.status == "ok"


def core_module():
    from mira import app as core

    return core
