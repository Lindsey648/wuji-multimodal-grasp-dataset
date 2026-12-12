"""Minimal loader for the OakInk-style Wuji glove dataset (no oikit needed).

    from oakink_wuji_loader import OakInkWuji
    ds = OakInkWuji("examples/sample_dataset")   # or the full dataset root
    print(ds.sequences())                       # ['TUB001_0002_0000/2026-12-11-20-01-02', ...]
    s = ds[0]                                   # one sample = one frame of one camera (as in seq_all.json)
    s["image"], s["cam_intr"], s["tactile"].shape, s["skeleton_xyz"].shape, s["sync_error_ms"]
"""
import json
import os
import pickle

import cv2
import numpy as np


class OakInkWuji:
    def __init__(self, root, load_images=True):
        self.root = root
        self.load_images = load_images
        self.samples = json.load(open(f"{root}/image/anno/seq_all.json"))      # [seq_id/ts, sbj_flag, frame, cam_id]
        self._seq = {}

    def sequences(self):
        return json.load(open(f"{self.root}/image/anno/seq_status.json"))

    def sequence(self, seq_ts):
        """All synchronized arrays + metadata of one sequence ('<seq_id>/<ts>')."""
        if seq_ts not in self._seq:
            d = f"{self.root}/extensions/wuji/{seq_ts.replace('/', '__')}"
            z = dict(np.load(f"{d}/wuji_synced.npz", allow_pickle=False))
            z["row_of_frame"] = {int(f): i for i, f in enumerate(z["frame_idx"])}
            z["info"] = json.load(open(f"{d}/sequence_info.json"))
            z["cameras"] = json.load(open(f"{d}/calib/cameras.json"))
            self._seq[seq_ts] = z
        return self._seq[seq_ts]

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, i):
        seq_ts, sbj, frame, cam_id = self.samples[i]
        seq_id, ts = seq_ts.split("/")
        z = self.sequence(seq_ts)
        r = z["row_of_frame"][frame]
        cam_name = ["zed_left", "zed_right"][cam_id]
        info_str = f"{seq_id}__{ts}__{sbj}__{frame}__{cam_id}"
        img_path = f"{self.root}/image/stream_release_v2/{seq_id}/{ts}/{cam_name}_{frame}.png"
        out = dict(info_str=info_str, seq_id=seq_id, ts=ts, frame=frame, cam_id=cam_id, cam_name=cam_name,
                   image_path=img_path,
                   cam_intr=pickle.load(open(f"{self.root}/image/anno/cam_intr/{info_str}.pkl", "rb")),
                   cam_extr=np.array(z["cameras"]["cameras"][cam_name]["cam_extr"]),
                   dist=np.array(z["cameras"]["cameras"][cam_name]["dist_k1_k2_p1_p2_k3"]),
                   t_camera_us=int(z["t_camera_us"][r]), phase=str(z["phase"][r]), corrupted_rgb=bool(z["corrupted_rgb"][r]),
                   tactile=z["tactile"][r].reshape(24, 31), joint_angles=z["joint_angles"][r],
                   skeleton_xyz=z["skeleton_xyz"][r], skeleton_quat_wxyz=z["skeleton_quat_wxyz"][r],
                   wrist_quat_wxyz=z["wrist_quat_wxyz"][r],
                   object_id=z["info"]["object_id"], intent_id=z["info"]["intent_id"], action=z["info"]["action"],
                   sync_error_ms={k[:-len("_sync_error_ms")]: float(z[k][r]) for k in z if k.endswith("_sync_error_ms")},
                   valid={k[:-len("_valid")]: bool(z[k][r]) for k in z if k.endswith("_valid")})
        if self.load_images:
            out["image"] = cv2.imread(img_path)[:, :, ::-1]          # RGB
        return out


if __name__ == "__main__":
    import sys
    # usage: python oakink_wuji_loader.py [dataset_root]   (default: the folder this file lives in, as shipped in a dataset)
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
    ds = OakInkWuji(root)
    print(len(ds), "samples;", ds.sequences())
    s = ds[0]
    print({k: (v.shape if hasattr(v, "shape") else v) for k, v in s.items() if k not in ("sync_error_ms", "valid")})
    print(s["sync_error_ms"], s["valid"])
