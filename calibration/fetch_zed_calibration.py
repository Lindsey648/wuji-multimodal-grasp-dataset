#!/usr/bin/env python3
"""Download the ZED Mini factory calibration (SN<serial>.conf) from Stereolabs into $ZED_CALIB_DIR.

    python calibration/fetch_zed_calibration.py              # serial read from the connected camera (USB sysfs)
    python calibration/fetch_zed_calibration.py --serial 12345678

The file holds per-resolution intrinsics/distortion for both eyes and the stereo extrinsics; it is
device-specific, so it is git-ignored.  No ZED SDK is needed.
"""
import argparse
import os
import sys
import urllib.request

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
from capture.zed_camera import zed_serial  # noqa: E402
from paths import ZED_CALIB_DIR  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", default=None)
    ap.add_argument("--out", default=ZED_CALIB_DIR)
    a = ap.parse_args()
    sn = a.serial or zed_serial()
    if not sn:
        sys.exit("no ZED camera serial found (is the camera connected?); pass --serial")
    os.makedirs(a.out, exist_ok=True)
    dst = os.path.join(a.out, f"SN{sn}.conf")
    with urllib.request.urlopen(f"https://calib.stereolabs.com/?SN={sn}", timeout=20) as r:
        text = r.read().decode()
    if "[LEFT_CAM_VGA]" not in text or "[STEREO]" not in text:
        sys.exit("unexpected response (no calibration sections); check the serial number")
    open(dst, "w").write(text)
    print("saved", dst)


if __name__ == "__main__":
    main()
