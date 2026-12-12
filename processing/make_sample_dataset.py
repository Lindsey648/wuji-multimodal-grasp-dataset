#!/usr/bin/env python3
"""Cut a small, shareable sample out of an exported dataset (same format, loads with the same loader).

    python processing/make_sample_dataset.py <dataset_root> examples/sample_dataset --frames 6

Keeps a few 'action'-phase frames per accepted sequence. Personal / device-identifying data are removed:
calibrated hand URDF and its path, Wuji user name, glove and camera serial numbers, absolute paths, and the
raw full-rate streams.
"""
import argparse
import csv
import json
import os
import shutil

import numpy as np

SCRUB_SEQ_KEYS = ("source_session", "glove", "taps")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--frames", type=int, default=6, help="frames per sequence")
    ap.add_argument("--sequences", default="", help="comma-separated <seq_id>/<ts> (default: all accepted)")
    a = ap.parse_args()
    if os.path.exists(a.dst):
        shutil.rmtree(a.dst)
    seqs = [s for s in a.sequences.split(",") if s] or json.load(open(f"{a.src}/image/anno/seq_status.json"))
    seq_all = []
    for st in seqs:
        seq_id, ts = st.split("/")
        E = f"{a.src}/extensions/wuji/{seq_id}__{ts}"
        z = dict(np.load(f"{E}/wuji_synced.npz"))
        act = np.where(z["phase"] == "action")[0]
        pool = act if len(act) >= a.frames else np.arange(len(z["frame_idx"]))
        rows = pool[np.linspace(0, len(pool) - 1, a.frames).round().astype(int)]
        frames = [int(f) for f in z["frame_idx"][rows]]
        O = f"{a.dst}/extensions/wuji/{seq_id}__{ts}"
        os.makedirs(f"{O}/calib", exist_ok=True)
        os.makedirs(f"{a.dst}/image/stream_release_v2/{seq_id}/{ts}", exist_ok=True)
        os.makedirs(f"{a.dst}/image/anno/cam_intr", exist_ok=True)
        for fr in frames:
            for cam_id, cam in enumerate(("zed_left", "zed_right")):
                shutil.copy2(f"{a.src}/image/stream_release_v2/{seq_id}/{ts}/{cam}_{fr}.png",
                             f"{a.dst}/image/stream_release_v2/{seq_id}/{ts}/{cam}_{fr}.png")
                n = f"{seq_id}__{ts}__0__{fr}__{cam_id}.pkl"
                shutil.copy2(f"{a.src}/image/anno/cam_intr/{n}", f"{a.dst}/image/anno/cam_intr/{n}")
                seq_all.append([st, 0, fr, cam_id])
        np.savez_compressed(f"{O}/wuji_synced.npz", **{k: v[rows] for k, v in z.items()})
        with open(f"{E}/frame_index.csv") as f:
            rd = list(csv.reader(f))
        keep = set(frames)
        with open(f"{O}/frame_index.csv", "w", newline="") as f:
            csv.writer(f).writerows([rd[0]] + [r for r in rd[1:] if int(r[0]) in keep])
        shutil.copy2(f"{E}/tactile_layout.json", f"{O}/tactile_layout.json")
        cams = json.load(open(f"{E}/calib/cameras.json"))
        cams.pop("serial", None)
        json.dump(cams, open(f"{O}/calib/cameras.json", "w"), indent=2)
        info = json.load(open(f"{E}/sequence_info.json"))
        for k in SCRUB_SEQ_KEYS:
            info.pop(k, None)
        info["subject"] = "participant 0000 (right hand)"
        info.update(n_frames=len(frames), sample_subset=dict(of_n_frames=int(len(z["frame_idx"])), frames=frames),
                    glove=dict(model="Wuji tactile glove (right)", hand_model="participant-calibrated URDF (not included)"))
        json.dump(info, open(f"{O}/sequence_info.json", "w"), indent=2)
    json.dump(seq_all, open(f"{a.dst}/image/anno/seq_all.json", "w"))
    json.dump(seqs, open(f"{a.dst}/image/anno/seq_status.json", "w"))
    print(f"sample: {len(seqs)} sequences, {len(seq_all)} samples -> {a.dst}")


if __name__ == "__main__":
    main()
