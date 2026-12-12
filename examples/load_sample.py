#!/usr/bin/env python3
"""Minimal example: iterate the bundled sample dataset with the custom loader.

    python examples/load_sample.py [dataset_root]
"""
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)
from dataset.oakink_wuji_loader import OakInkWuji  # noqa: E402

root = sys.argv[1] if len(sys.argv) > 1 else os.path.join(_REPO, "examples", "sample_dataset")
ds = OakInkWuji(root)
print(f"{len(ds)} samples in {len(ds.sequences())} sequences")
for seq in ds.sequences():
    z = ds.sequence(seq)
    print(f"  {seq}: {z['info']['trial']:18s} frames={len(z['frame_idx'])} tactile={z['tactile'].shape} "
          f"skeleton={z['skeleton_xyz'].shape} joint_angles={z['joint_angles'].shape}")
s = ds[0]
print("sample 0:", s["info_str"], "| image", s["image"].shape, "| K", s["cam_intr"].round(1).tolist()[0],
      "| valid", s["valid"], "| phase", s["phase"])
print("sync error (ms):", {k: round(v, 3) for k, v in s["sync_error_ms"].items()})
active = s["tactile"][s["tactile"] >= 0]
print(f"tactile: {active.size} sensing cells, max {active.max():.3f}; wrist quat {s['wrist_quat_wxyz'].round(3)}")
