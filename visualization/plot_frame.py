#!/usr/bin/env python3
"""Render one synchronized frame from a dataset: stereo RGB, 24x31 tactile map, 21-joint skeleton, joint angles.

    python visualization/plot_frame.py examples/sample_dataset --index 0 --out frame.png
"""
import argparse
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
from dataset.oakink_wuji_loader import OakInkWuji  # noqa: E402

BONES = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (0, 9), (9, 10), (10, 11), (11, 12),
         (0, 13), (13, 14), (14, 15), (15, 16), (0, 17), (17, 18), (18, 19), (19, 20), (5, 9), (9, 13), (13, 17)]
FINGERS = ["thumb", "index", "middle", "ring", "little"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--index", type=int, default=0, help="sample index in seq_all.json (left camera is used)")
    ap.add_argument("--out", default="frame.png")
    a = ap.parse_args()
    ds = OakInkWuji(a.root)
    s = ds[a.index]
    if s["cam_id"] != 0:
        s = ds[a.index - 1]
    right = ds[a.index + 1] if a.index + 1 < len(ds) and ds.samples[a.index + 1][2] == s["frame"] else None
    fig = plt.figure(figsize=(15, 7.2))
    gs = fig.add_gridspec(2, 4, height_ratios=[1, 1])
    ax = fig.add_subplot(gs[0, 0:2]); ax.imshow(s["image"]); ax.set_title(f"zed_left  frame {s['frame']}"); ax.axis("off")
    if right:
        ax = fig.add_subplot(gs[0, 2:4]); ax.imshow(right["image"]); ax.set_title("zed_right (same exposure)"); ax.axis("off")
    ax = fig.add_subplot(gs[1, 0])
    t = np.ma.masked_less(s["tactile"], 0)
    im = ax.imshow(t, cmap="inferno", vmin=0, vmax=max(0.05, float(t.max())))
    ax.set_title(f"tactile 24x31 (err {s['sync_error_ms']['tactile']:+.2f} ms)"); ax.set_xticks([]); ax.set_yticks([])
    fig.colorbar(im, ax=ax, fraction=0.04)
    P = s["skeleton_xyz"] * 1000
    for k, (i, j, lab) in enumerate([(0, 2, "x–z"), (1, 2, "y–z")]):
        ax = fig.add_subplot(gs[1, 1 + k])
        for b0, b1 in BONES:
            ax.plot(P[[b0, b1], i], P[[b0, b1], j], "-", color="#555", lw=1.5)
        ax.plot(P[:, i], P[:, j], "o", ms=4, color="#1f77b4")
        ax.plot(P[[4, 8, 12, 16, 20], i], P[[4, 8, 12, 16, 20], j], "o", ms=5, color="#ff7f0e")
        ax.set_aspect("equal"); ax.set_title(f"skeleton {lab}, wrist frame (mm)")
    ax = fig.add_subplot(gs[1, 3])
    A = s["joint_angles"]
    for f in range(5):
        ax.bar(np.arange(5) + f * 6, A[f], color=f"C{f}", label=FINGERS[f])
    ax.set_xticks([2 + 6 * f for f in range(5)]); ax.set_xticklabels(FINGERS, fontsize=8)
    ax.set_title(f"joint angles (rad), err {s['sync_error_ms']['hand_joint_angles']:+.2f} ms")
    fig.suptitle(f"{s['seq_id']} / {s['ts']}  —  {s['action']}  —  phase: {s['phase']}", fontsize=11)
    fig.tight_layout()
    fig.savefig(a.out, dpi=100)
    print("saved", a.out)


if __name__ == "__main__":
    main()
