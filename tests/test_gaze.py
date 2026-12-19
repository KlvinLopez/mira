"""Offline tests for the gaze source interface (gaze.py): no tracker needed."""

import pytest

from mira import gaze


class _Fake(gaze.GazeSource):
    name = "fake"

    def start(self):
        self.status = "ok"

    def stop(self):
        pass


def test_samples_come_back_in_order_with_lost_eyes_as_none():
    s = _Fake()
    s.sample(0.25, 0.5, t=10.0)
    s.lost(t=10.1)
    s.sample(1.2, -0.1, t=10.2)  # past the display area's edges: kept, --extend uses it
    assert s.since(9.0) == [(10.0, (0.25, 0.5)), (10.1, None), (10.2, (1.2, -0.1))]
    assert s.since(10.05) == [(10.1, None), (10.2, (1.2, -0.1))]


def test_only_the_last_few_seconds_are_kept_in_memory():
    s = _Fake()
    for i in range(s.KEEP + 50):
        s.sample(0.5, 0.5, t=float(i))
    kept = s.since(-1)
    assert len(kept) == s.KEEP and kept[0][0] == 50.0


def test_a_paused_source_keeps_no_gaze():
    s = _Fake()
    s.sample(0.5, 0.5)
    s.head_pose((0, 0, 600), (0, 0, 0))
    s.pause(True)
    assert s.paused and s.status == "paused"
    assert s.since(0) == [] and s.latest() is None and s.head() is None  # dropped at once
    s.sample(0.4, 0.4)
    s.lost()
    s.head_pose((0, 0, 600), (0, 0, 0))
    assert s.since(0) == [] and s.head() is None
    s.pause(False)
    s.sample(0.3, 0.3)
    assert s.latest().x == 0.3 and s.status == "ok"


def test_the_latest_point_goes_stale():
    s = _Fake()
    s.sample(0.5, 0.5, t=0.0)  # long ago
    assert s.latest() is None
    s.sample(0.5, 0.6)
    assert s.latest().y == 0.6


def test_the_config_names_a_source_by_name_or_by_module_and_class():
    from mira import mouse, tobii

    assert isinstance(gaze.open_source({}), tobii.TobiiGaze)  # Tobii by default
    assert isinstance(gaze.open_source({"tracker": "Mouse"}), mouse.MouseGaze)
    t = gaze.open_source({"tracker": "tobii", "tobii_dll": r"D:\tobii\tobii_stream_engine.dll"})
    assert str(t.dll_path) == r"D:\tobii\tobii_stream_engine.dll"
    assert isinstance(gaze.open_source({"tracker": "mira.mouse:MouseGaze"}), mouse.MouseGaze)  # "module:Class"


@pytest.mark.parametrize("spec, why", [("eyetribe", "use 'tobii' or 'mouse'"), ("nowhere.at_all:Source", "cannot load"),
                                       ("mira.gaze:Gaze", "not a GazeSource")])
def test_a_wrong_tracker_says_what_to_write(spec, why):
    with pytest.raises(gaze.GazeError, match=why):
        gaze.open_source({"tracker": spec})


def test_a_missing_tobii_install_says_so_before_loading_anything(tmp_path):
    from mira import tobii

    t = tobii.TobiiGaze(tmp_path / "none.dll")
    with pytest.raises(gaze.GazeError, match="install Tobii Experience"):
        t.start()
    t.stop()  # stopping a source that never started is fine


def test_the_mouse_source_follows_the_screen_it_is_told():
    from mira import mouse

    assert gaze.open_source({"tracker": "mouse", "screen": "DISPLAY2"}).screen_name == "DISPLAY2"
    m = gaze.open_source({"tracker": "mouse", "screen": "auto"})
    assert m.screen_name == "" and m.mounted_on() is None  # the main screen, once started
    assert isinstance(m, mouse.MouseGaze)
