#!/usr/bin/env python3
"""ZED Mini as a plain UVC/V4L2 stereo camera (no ZED SDK): side-by-side frame -> left / right RGB.

Timestamps: the native V4L2 buffer timestamp (CLOCK_MONOTONIC, set by uvcvideo when the frame's first USB
packet arrives), read through OpenCV's CAP_PROP_POS_MSEC.  It is mapped onto the common clock (host
CLOCK_REALTIME, epoch µs) with an offset (realtime - monotonic) sampled at every frame, so NTP slews are tracked.

    python capture/zed_camera.py         # live preview, VGA 2 x 672x376 @ 30 (q / Esc to quit)
    python capture/zed_camera.py --mode 1080     # 2 x 1920x1080 @ 30
"""
import argparse
import os
import sys
import threading
import time

import cv2

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
from paths import ZED_CALIB_DIR  # noqa: E402
MODES = {"720": (2560, 720, 30), "1080": (3840, 1080, 30), "vga": (1344, 376, 30), "2k": (4416, 1242, 15)}
CALIB_DIR = ZED_CALIB_DIR


def mono_to_realtime_offset_us():
    """realtime - monotonic, in µs, from a tight (realtime, monotonic, realtime) bracket."""
    r1 = time.clock_gettime_ns(time.CLOCK_REALTIME)
    m = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
    r2 = time.clock_gettime_ns(time.CLOCK_REALTIME)
    return ((r1 + r2) // 2 - m) // 1000, (r2 - r1) // 1000


def find_zed_device():
    for n in sorted(os.listdir("/sys/class/video4linux")):
        try:
            name = open(f"/sys/class/video4linux/{n}/name").read().strip()
            idx = open(f"/sys/class/video4linux/{n}/index").read().strip()
        except OSError:
            continue
        if "ZED" in name and idx == "0":                # index 0 = the capture node (index 1 = metadata)
            return f"/dev/{n}"
    return None


def zed_serial():
    base = "/sys/bus/usb/devices"
    for d in os.listdir(base):
        try:
            if open(f"{base}/{d}/idVendor").read().strip() == "2b03" and \
                    open(f"{base}/{d}/idProduct").read().strip() == "f681":
                return open(f"{base}/{d}/serial").read().strip()
        except OSError:
            continue
    return None


class ZedV4L2:
    def __init__(self, device=None, mode="vga"):
        self.device = device or find_zed_device()
        if not self.device:
            raise RuntimeError("no ZED video device (/dev/videoN with name ZED*) found")
        w, h, fps = MODES[mode]
        cap = cv2.VideoCapture(self.device, cv2.CAP_V4L2)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"YUYV"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
        cap.set(cv2.CAP_PROP_FPS, fps)
        self.width, self.height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.fps = cap.get(cv2.CAP_PROP_FPS)
        if (self.width, self.height) != (w, h):
            raise RuntimeError(f"camera gave {self.width}x{self.height}, wanted {w}x{h}")
        self.cap, self.mode = cap, mode
        self.serial = zed_serial()

    def info(self):
        calib = f"{CALIB_DIR}/SN{self.serial}.conf" if self.serial else None
        return dict(device=self.device, mode=self.mode, side_by_side=[self.width, self.height], fps=self.fps,
                    eye_size=[self.width // 2, self.height], serial=self.serial,
                    calibration_file=calib if calib and os.path.exists(calib) else None,
                    timestamp="V4L2 buffer timestamp (CLOCK_MONOTONIC, uvcvideo start-of-frame) + "
                              "(CLOCK_REALTIME - CLOCK_MONOTONIC) sampled per frame")

    def read(self):
        """-> (ok, left, right, ts) with ts = dict(v4l2_mono_us, mono_to_realtime_us, t_common_us, host_rx_us)."""
        if not self.cap.grab():
            return False, None, None, None
        rx = time.time_ns() // 1000
        buf_mono_us = int(round(self.cap.get(cv2.CAP_PROP_POS_MSEC) * 1000))
        off, bracket = mono_to_realtime_offset_us()
        ok, img = self.cap.retrieve()
        if not ok:
            return False, None, None, None
        half = img.shape[1] // 2
        return True, img[:, :half], img[:, half:], dict(v4l2_mono_us=buf_mono_us, mono_to_realtime_us=off,
                                                        offset_bracket_us=bracket, t_common_us=buf_mono_us + off,
                                                        host_rx_us=rx)

    def release(self):
        self.cap.release()


def preview(a):
    cam = ZedV4L2(a.device, a.mode)
    print(cam.info(), flush=True)
    win = "ZED Mini live stereo (left | right)  q/Esc = quit"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(win, 1280, 360 if cam.height <= 720 else 360)
    last, n, t0, fps = None, 0, time.monotonic(), 0.0
    gaps = 0
    while True:
        ok, L, R, ts = cam.read()
        if not ok:
            print("read failed", flush=True)
            break
        if last is not None and ts["v4l2_mono_us"] - last > 1.5e6 / cam.fps:
            gaps += 1
        last = ts["v4l2_mono_us"]
        n += 1
        if time.monotonic() - t0 >= 1.0:
            fps, n, t0 = n / (time.monotonic() - t0), 0, time.monotonic()
        view = cv2.resize(cv2.hconcat([L, R]), (1280, int(1280 * cam.height / cam.width)))
        lat = (ts["host_rx_us"] - ts["t_common_us"]) / 1000
        cv2.putText(view, f"LEFT  {fps:4.1f} fps  rx-capture {lat:5.1f} ms  frame gaps {gaps}", (10, 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        cv2.putText(view, "RIGHT", (650, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        cv2.imshow(win, view)
        k = cv2.waitKey(1) & 0xFF
        if k in (27, ord("q")) or cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
            break
    cam.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--device", default=None)
    ap.add_argument("--mode", default="vga", choices=sorted(MODES))
    preview(ap.parse_args())
