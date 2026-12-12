#!/usr/bin/env python3
"""Hardware-free tests: synchronizer, tap detector, loader on the bundled sample.

    python tests/test_core.py        (or: python -m pytest tests)
"""
import os
import sys
import time

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)
from capture.tap_detector import _selftest  # noqa: E402
from dataset.oakink_wuji_loader import OakInkWuji  # noqa: E402
from synchronization.sync_core import CameraRefSynchronizer, TopicCache, now_us  # noqa: E402


def test_cache_closest():
    c = TopicCache("x", keep_s=1.0)
    for t in (1000, 9000, 17000, 25000):
        c.add(t, t)
    assert c.closest(12000)[0] == 9000 and c.closest(14000)[0] == 17000
    c.add(5000, "late")                                   # out-of-order insert keeps the queue sorted
    assert c.closest(5100) == (5000, "late") and c.n_out_of_order == 1


def test_camera_reference_matching():
    out = []
    a, b = TopicCache("a"), TopicCache("b")
    sync = CameraRefSynchronizer({"a": a, "b": b}, tolerance_ms=10, max_wait_ms=30, on_sample=out.append)
    sync.start()
    t0 = now_us()
    for k in range(-5, 40):                               # 'a' at 120 Hz, 'b' only during the first half
        a.add(t0 + int(k * 8333), k)
        if k < 15:
            b.add(t0 + int(k * 8333) + 3000, k)
    sync.push_frame(t0 + 20000, "f0")                     # b within tolerance
    sync.push_frame(t0 + 300000, "f1")                    # b missing (> 10 ms away)
    time.sleep(0.4)
    sync.stop()
    assert [s["frame"] for s in out] == ["f0", "f1"]
    s0, s1 = out
    assert s0["topics"]["a"]["status"] == "ok" and abs(s0["topics"]["a"]["sync_error_us"]) <= 4200
    assert s0["topics"]["b"]["status"] == "ok"
    assert s1["topics"]["b"]["status"] == "missing"


def test_tap_detector():
    _selftest()


def test_loader_sample():
    ds = OakInkWuji(os.path.join(_REPO, "examples", "sample_dataset"))
    assert len(ds) > 0 and len(ds.sequences()) == 4
    s = ds[0]
    assert s["image"].shape == (376, 672, 3) and s["tactile"].shape == (24, 31)
    assert s["skeleton_xyz"].shape == (21, 3) and s["joint_angles"].shape == (5, 5) and s["cam_intr"].shape == (3, 3)
    assert all(s["valid"].values()) and all(abs(e) <= 10 for e in s["sync_error_ms"].values())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
