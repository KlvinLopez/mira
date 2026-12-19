"""Gaze from a Tobii consumer eye tracker (tested: Tobii Eye Tracker 5), through Tobii's Stream Engine.

The Stream Engine DLL comes with Tobii Experience, Tobii's own app; Mira does not
ship it, it loads it from where Tobii installed it. The tracker is opened for
*interactive* use (the field of use Tobii's consumer trackers are licensed for):
samples move the pointer and are never written to disk or sent anywhere.

This is the only module that talks to the tracker. gaze.py has the interface
Mira reads, for adding other eye trackers.

Where the declarations below come from: every function, struct, callback type and constant is the one
in Tobii's public Stream Engine 4.x headers (tobii.h, tobii_streams.h, tobii_config.h), written again
for ctypes; the calling convention is theirs too (cdecl). Nothing was taken from the DLL itself, and
no Tobii header or file is copied into Mira. The rest is Mira's own choices: where Tobii Experience
puts the DLL, and treating a driver error like a dropped connection.
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import CFUNCTYPE, POINTER, Structure, c_char_p, c_float, c_int, c_int64, c_void_p
from pathlib import Path

from .gaze import GazeError, GazeSource
from .i18n import tr

DEFAULT_DLL = Path(r"C:\Program Files\Tobii\Tobii EyeX\tobii_stream_engine.dll")

NO_ERROR = 0
TIMED_OUT = 6
CONNECTION_FAILED = 5
CONNECTION_FAILED_DRIVER = 18
FIELD_OF_USE_INTERACTIVE = 1
VALID = 1


class _GazePoint(Structure):
    _fields_ = [("timestamp_us", c_int64), ("validity", c_int), ("position_xy", c_float * 2)]


class _DisplayArea(Structure):
    _fields_ = [("top_left", c_float * 3), ("top_right", c_float * 3), ("bottom_left", c_float * 3)]


class _HeadPose(Structure):
    _fields_ = [("timestamp_us", c_int64), ("position_validity", c_int), ("position_xyz", c_float * 3),
                ("rotation_validity_xyz", c_int * 3), ("rotation_xyz", c_float * 3)]


_URL_CB = CFUNCTYPE(None, c_char_p, c_void_p)
_GAZE_CB = CFUNCTYPE(None, POINTER(_GazePoint), c_void_p)
_HEAD_CB = CFUNCTYPE(None, POINTER(_HeadPose), c_void_p)


class TobiiError(GazeError):
    pass


class TobiiGaze(GazeSource):
    """Reads gaze (and head pose, if the tracker gives it) on a background thread."""

    name = "Tobii"

    def __init__(self, dll_path: Path = DEFAULT_DLL):
        super().__init__()
        self.dll_path = Path(dll_path)
        self._dll = None
        self._api = c_void_p()
        self._device = c_void_p()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.url = ""
        # Kept on self: ctypes callbacks must outlive the C side's use of them.
        self._gaze_cb = _GAZE_CB(self._on_gaze)
        self._head_cb = _HEAD_CB(self._on_head)

    @classmethod
    def from_config(cls, cfg: dict) -> TobiiGaze:
        return cls(Path(cfg.get("tobii_dll") or DEFAULT_DLL))

    # -- GazeSource -------------------------------------------------------
    def start(self) -> None:
        if not self.dll_path.is_file():
            raise TobiiError(tr(f"no está el Stream Engine de Tobii en {self.dll_path}: instala Tobii Experience "
                                "(o pon tobii_dll en mira.toml)",
                                f"no Tobii Stream Engine at {self.dll_path}: install Tobii Experience "
                                "(or set tobii_dll in mira.toml)"))
        self._dll = ctypes.CDLL(str(self.dll_path))
        self._dll.tobii_error_message.restype = c_char_p
        self._check(self._dll.tobii_api_create(ctypes.byref(self._api), None, None), "api_create")
        self._open()
        # "tobii-prp://IS5FF-012345678901" -> "Tobii IS5FF": the model, not the serial number after it
        self.name = f"Tobii {self.url.split('://')[-1].split('-')[0]}"
        self._thread = threading.Thread(target=self._run, name="tobii-gaze", daemon=True)
        self._thread.start()

    def display_area_mm(self) -> tuple[float, float] | None:
        """Width and height of the screen set up in Tobii Experience, in mm (None if unset)."""
        da = _DisplayArea()
        if self._dll.tobii_get_display_area(self._device, ctypes.byref(da)) != NO_ERROR:
            return None
        w = sum((a - b) ** 2 for a, b in zip(da.top_right, da.top_left)) ** 0.5
        h = sum((a - b) ** 2 for a, b in zip(da.bottom_left, da.top_left)) ** 0.5
        return (w, h) if w > 50 and h > 50 else None  # an unset display area is a few mm

    def pause(self, paused: bool) -> None:
        """Stop or restart the gaze (and head) data. The tracker thread does it between callbacks: the
        engine may not be called from inside its own callbacks, and the device belongs to that thread."""
        self._want_paused = paused  # samples are dropped from now on; _apply_pause unsubscribes

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        if self._dll is None:
            return
        if self._device:
            if not self.paused:
                self._dll.tobii_gaze_point_unsubscribe(self._device)
            self._dll.tobii_device_destroy(self._device)
        if self._api:
            self._dll.tobii_api_destroy(self._api)

    # -- internals --------------------------------------------------------
    def _apply_pause(self) -> None:
        want = self._want_paused
        if want == self.paused:
            return
        if want:
            self._dll.tobii_gaze_point_unsubscribe(self._device)
            if self.has_head_pose:
                self._dll.tobii_head_pose_unsubscribe(self._device)
        else:
            self._check(self._dll.tobii_gaze_point_subscribe(self._device, self._gaze_cb, None), "gaze_subscribe")
            if self.has_head_pose:
                self._dll.tobii_head_pose_subscribe(self._device, self._head_cb, None)
        self._set_paused(want)

    def _check(self, err: int, what: str) -> None:
        if err != NO_ERROR:
            raise TobiiError(f"{what}: {self._dll.tobii_error_message(err).decode()} ({err})")

    def _open(self) -> None:
        urls: list[str] = []
        cb = _URL_CB(lambda url, _ud: urls.append(url.decode()))
        self._check(self._dll.tobii_enumerate_local_device_urls(self._api, cb, None), "enumerate")
        if not urls:
            raise TobiiError(tr(
                "no se encontró ningún rastreador: revisa el cable USB y que el servicio de Tobii "
                "(para el Eye Tracker 5: TobiiIS5LEYETRACKER5) esté corriendo",
                "no eye tracker found: check the USB cable and that the Tobii runtime service "
                "(for the Eye Tracker 5: TobiiIS5LEYETRACKER5) is running"
            ))
        self.url = urls[0]
        self._check(
            self._dll.tobii_device_create(
                self._api, self.url.encode(), FIELD_OF_USE_INTERACTIVE, ctypes.byref(self._device)
            ),
            "device_create",
        )
        self._check(self._dll.tobii_gaze_point_subscribe(self._device, self._gaze_cb, None), "gaze_subscribe")
        # Head pose is optional: some trackers or licenses do not give it.
        self.has_head_pose = self._dll.tobii_head_pose_subscribe(self._device, self._head_cb, None) == NO_ERROR
        self.status = "ok"

    def _on_gaze(self, gp, _ud) -> None:
        p = gp.contents
        if p.validity == VALID:
            self.sample(p.position_xy[0], p.position_xy[1])
        else:
            self.lost()

    def _on_head(self, hp, _ud) -> None:
        p = hp.contents
        if p.position_validity == VALID and all(v == VALID for v in p.rotation_validity_xyz):
            self.head_pose(tuple(p.position_xyz), tuple(p.rotation_xyz))

    def _run(self) -> None:
        devices = (c_void_p * 1)(self._device)
        while not self._stop.is_set():
            try:
                self._apply_pause()
            except TobiiError:
                time.sleep(0.5)  # could not restart the gaze: tried again on the next turn
            err = self._dll.tobii_wait_for_callbacks(1, devices)
            if err in (NO_ERROR, TIMED_OUT):
                err = self._dll.tobii_device_process_callbacks(self._device)
            if err in (CONNECTION_FAILED, CONNECTION_FAILED_DRIVER):
                self.status = "reconnecting"
                while not self._stop.is_set() and self._dll.tobii_device_reconnect(self._device) != NO_ERROR:
                    time.sleep(1.0)
                self.status = "paused" if self.paused else "ok"
            elif err not in (NO_ERROR, TIMED_OUT):
                time.sleep(0.05)
