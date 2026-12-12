#!/usr/bin/env python3
"""Export one verified realtime_sync session into the OakInk-Image-style dataset (+ Wuji extensions).

    python processing/export_oakink.py <session_dir> --trial tube_pinch [--root $WUJI_DATASET] [--not-accepted]

Images are hard-linked (no copies; raw session stays untouched).  Official OakInk names are used where an
equivalent exists; everything Wuji-specific goes to extensions/wuji/<seq_id>__<ts>/.  See dataset/README.md.
"""
import argparse
import csv
import glob
import hashlib
import json
import os
import pickle
import shutil
import time

import sys

import cv2
import numpy as np

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
from capture.trials import TRIALS  # noqa: E402
from paths import DATASET_DIR, REPO  # noqa: E402

ROOT_DEFAULT = DATASET_DIR
SUBJECT_ID = "0000"          # single participant (right hand)
SBJ_FLAG = 0                 # OakInk: 0 = main subject
CAMS = [(0, "zed_left", "left", "LEFT"), (1, "zed_right", "right", "RIGHT")]

UNAVAILABLE = {
    "image/anno/hand_j": "21x3 joints in CAMERA space need the glove->camera transform (hand-eye calibration); "
                         "not measured. Joints are given in the glove wrist frame (extensions .../wuji_synced.npz skeleton_xyz).",
    "image/anno/hand_v": "MANO vertices: no MANO fit.",
    "image/anno/general_info": "needs MANO hand_pose/hand_shape/hand_tsl and object pose; not available.",
    "image/anno/obj_transf": "object 6D pose (T_c_o): no object tracking / meshes.",
    "image/obj/<object_id>.obj": "no object meshes scanned.",
    "image/anno/split": "no train/test split defined.",
    "MANO parameters": "not fitted; the calibrated Wuji URDF hand model is provided instead.",
}


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def link(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst):
        return
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def read_conf(path):
    sec, out = None, {}
    for line in open(path):
        line = line.strip()
        if line.startswith("["):
            sec = line.strip("[]")
            out[sec] = {}
        elif "=" in line and sec:
            k, v = line.split("=", 1)
            try:
                out[sec][k] = float(v)
            except ValueError:
                out[sec][k] = v.strip()
    return out


def cameras(conf_path, w, h):
    c = read_conf(conf_path)
    res = {(672, 376): "VGA", (1280, 720): "HD", (1920, 1080): "FHD", (2208, 1242): "2K"}[(w, h)]
    st = c["STEREO"]
    R, _ = cv2.Rodrigues(np.array([st[f"RX_{res}"], st[f"CV_{res}"], st[f"RZ_{res}"]]))
    T_r_l = np.eye(4)
    T_r_l[:3, :3] = R
    T_r_l[:3, 3] = np.array([-st["Baseline"], st["TY"], st["TZ"]]) / 1000.0
    out = {}
    for cam_id, name, eye, key in CAMS:
        p = c[f"{key}_CAM_{res}"]
        K = np.array([[p["fx"], 0, p["cx"]], [0, p["fy"], p["cy"]], [0, 0, 1]])
        out[name] = dict(cam_id=cam_id, image_size_wh=[w, h], calib_section=f"{key}_CAM_{res}", cam_intr=K.tolist(),
                         dist_k1_k2_p1_p2_k3=[p["k1"], p["k2"], p["p1"], p["p2"], p["k3"]],
                         cam_extr=(np.eye(4) if eye == "left" else T_r_l).tolist())
    return out, dict(world_frame="left camera optical frame (x right, y down, z forward, metres)",
                     cam_extr_convention="T_c_w (world -> camera), as OakInk general_info['cam_extr']",
                     stereo_source="ZED factory calibration [STEREO]: R = Rodrigues(RX, CV, RZ), t = (-Baseline, TY, TZ) mm "
                                   "(Stereolabs zed-opencv-native convention: X_right = R X_left + t)",
                     images="raw sensor images, NOT rectified / undistorted")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("session")
    ap.add_argument("--trial", required=True, choices=sorted(TRIALS))
    ap.add_argument("--root", default=ROOT_DEFAULT)
    ap.add_argument("--not-accepted", action="store_true", help="export, but leave out of seq_all/seq_status")
    a = ap.parse_args()
    S = a.session.rstrip("/")
    meta = json.load(open(f"{S}/meta.json"))
    summ = json.load(open(f"{S}/summary.json"))
    ver = json.load(open(f"{S}/verify/verification.json"))
    info_t = TRIALS[a.trial]
    seq_id = f"{info_t['object_id']}_{info_t['intent_id']}_{SUBJECT_ID}"
    ts = time.strftime("%Y-%m-%d-%H-%M-%S", time.localtime(meta["started_host_us"] / 1e6))
    R = a.root
    E = f"{R}/extensions/wuji/{seq_id}__{ts}"
    img_dir = f"{R}/image/stream_release_v2/{seq_id}/{ts}"
    os.makedirs(E, exist_ok=True)
    os.makedirs(f"{R}/image/anno/cam_intr", exist_ok=True)

    synced = [json.loads(l) for l in open(f"{S}/synced.jsonl")]
    N = len(synced)
    corrupt = set(ver["checks"]["camera"]["green_line_corrupted_frames"]["frame_indices"])
    frames = [s["frame_idx"] for s in synced]
    assert frames == sorted(frames) and len(set(frames)) == N

    # ---------------- images (hard links), official naming [cam_name]_[frame].png
    ext = os.path.splitext(synced[0]["image"]["left"])[1]
    for s in synced:
        for _, name, eye, _ in CAMS:
            link(f"{S}/{s['image'][eye]}", f"{img_dir}/{name}_{s['frame_idx']}{ext}")
    h, w = cv2.imread(f"{S}/{synced[0]['image']['left']}").shape[:2]

    # ---------------- cameras
    conf = meta["camera"].get("calibration_file")
    cams, cam_notes = cameras(conf, w, h)
    os.makedirs(f"{E}/calib", exist_ok=True)
    shutil.copy2(conf, f"{E}/calib/")
    json.dump(dict(cameras=cams, **cam_notes, serial=meta["camera"].get("serial")), open(f"{E}/calib/cameras.json", "w"), indent=2)
    urdf = meta["profile"].get("right_hand_urdf")
    if urdf and os.path.exists(urdf):
        shutil.copy2(urdf, f"{E}/calib/right_hand.urdf")
    for s in synced:
        for cam_id, name, _, _ in CAMS:
            p = f"{R}/image/anno/cam_intr/{seq_id}__{ts}__{SBJ_FLAG}__{s['frame_idx']}__{cam_id}.pkl"
            if not os.path.exists(p):
                with open(p, "wb") as f:
                    pickle.dump(np.array(cams[name]["cam_intr"], np.float32), f, protocol=4)

    # ---------------- synced arrays
    def arr(shape, fill=np.nan, dt=np.float32):
        return np.full((N,) + shape, fill, dt)

    topics = list(synced[0]["topics"].keys())
    T = {n: dict(t=np.full(N, -1, np.int64), err=arr(()), ok=np.zeros(N, bool)) for n in topics}
    tactile, ja, jc = arr((744,)), arr((5, 5)), arr((5,))
    skx, skq, wq = arr((21, 3)), arr((21, 4)), arr((4,))
    imu_a, imu_g = arr((3,)), arr((3,))
    joint_names = None
    for i, s in enumerate(synced):
        for n, v in s["topics"].items():
            if v["status"] != "ok":
                continue
            T[n]["t"][i], T[n]["err"][i], T[n]["ok"][i] = v["t_original_us"], v["sync_error_ms"], True
            d = v["data"]
            if n == "tactile":
                tactile[i] = d["data"]
            elif n == "hand_joint_angles":
                ja[i] = [f["angles"] for f in d["fingers"]]
                jc[i] = [f["confidence"] for f in d["fingers"]]
            elif n == "hand_skeleton":
                skx[i] = [j["pose"]["position"] for j in d["joints"]]
                skq[i] = [[j["pose"]["orientation"][k] for k in "wxyz"] for j in d["joints"]]
                joint_names = joint_names or [j["name"] for j in d["joints"]]
            elif n == "tf":
                r = d["transforms"][0]["rotation"]
                wq[i] = [r[k] for k in "wxyz"]
            elif n == "imu_raw/palm":
                imu_a[i] = [d["linear_acceleration"][k] for k in "xyz"]
                imu_g[i] = [d["angular_velocity"][k] for k in "xyz"]
    tcam = np.array([s["t_camera_us"] for s in synced], np.int64)
    corrupted = np.array([f in corrupt for f in frames])

    # phases from the detected taps (common clock)
    det = summ.get("tap_detector") or {}
    if os.path.exists(f"{S}/tap_events_offline.json"):          # offline re-detection (current thresholds) wins
        det = json.load(open(f"{S}/tap_events_offline.json"))["summary"]
        det["source"] = "offline replay of raw streams (tap_events_offline.json)"
    else:
        det["source"] = "online detector during recording"
    phase = np.array(["unknown"] * N, dtype=object)
    op, cl = det.get("open_pair_us"), det.get("close_pair_us")
    if op:
        phase[:] = "pre_tap"
        phase[tcam >= op[0]] = "open_double_tap"
        phase[tcam > op[1] + 150_000] = "action"
        if cl:
            phase[tcam >= cl[0] - 150_000] = "close_double_tap"
            phase[tcam > cl[1] + 150_000] = "post_tap"
    key = lambda n: n.replace("/", "_")  # noqa: E731
    npz = dict(frame_idx=np.array(frames), t_camera_us=tcam, corrupted_rgb=corrupted, phase=phase.astype("U16"),
               tactile=tactile, joint_angles=ja, joint_confidence=jc, skeleton_xyz=skx, skeleton_quat_wxyz=skq,
               wrist_quat_wxyz=wq, imu_linear_acceleration=imu_a, imu_angular_velocity=imu_g)
    for n in topics:
        npz[f"{key(n)}_t_original_us"] = T[n]["t"]
        npz[f"{key(n)}_sync_error_ms"] = T[n]["err"]
        npz[f"{key(n)}_valid"] = T[n]["ok"]
    np.savez_compressed(f"{E}/wuji_synced.npz", **npz)

    # ---------------- frame index
    with open(f"{E}/frame_index.csv", "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["frame", "info_str_cam0", "image_left", "image_right", "t_camera_us", "phase", "corrupted_rgb"]
                    + sum([[f"{key(n)}_status", f"{key(n)}_t_original_us", f"{key(n)}_sync_error_ms"] for n in topics], []))
        for i, s in enumerate(synced):
            fr = s["frame_idx"]
            row = [fr, f"{seq_id}__{ts}__{SBJ_FLAG}__{fr}__0",
                   f"image/stream_release_v2/{seq_id}/{ts}/zed_left_{fr}{ext}",
                   f"image/stream_release_v2/{seq_id}/{ts}/zed_right_{fr}{ext}", tcam[i], phase[i], int(corrupted[i])]
            for n in topics:
                ok = T[n]["ok"][i]
                row += ["ok" if ok else "missing", T[n]["t"][i] if ok else "", f"{T[n]['err'][i]:.3f}" if ok else ""]
            wr.writerow(row)

    # ---------------- raw streams + verification (hard links)
    for p in glob.glob(f"{S}/raw/*") + [f"{S}/{x}" for x in ("synced.jsonl", "meta.json", "summary.json", "tap_events.jsonl",
                                                             "tap_events_offline.json")]:
        if os.path.exists(p):
            link(p, f"{E}/raw/{os.path.basename(p)}")
    for p in glob.glob(f"{S}/verify/*"):                 # verification may be re-run: always refresh these links
        dst = f"{E}/verify/{os.path.basename(p)}"
        if os.path.exists(dst):
            os.remove(dst)
        link(p, dst)

    valid = ~(tactile[np.where(T["tactile"]["ok"])[0][0]] < 0) if T["tactile"]["ok"].any() else None
    json.dump(dict(layout="744 values = 24 rows x 31 cols, row-major (index = row*31 + col); -1 = no sensor at this cell",
                   rows=24, cols=31, valid_mask=valid.reshape(24, 31).astype(int).tolist() if valid is not None else None,
                   units="Wuji normalized pressure (unitless, 0..~1)"), open(f"{E}/tactile_layout.json", "w"))
    info = dict(
        seq_id=seq_id, ts=ts, info_str_pattern="[seq_id]__[ts]__[sbj_flag]__[frame]__[cam_id]", trial=a.trial,
        accepted=not a.not_accepted, **info_t, subject_id=SUBJECT_ID, subject="participant 0000 (right hand)",
        n_frames=N, fps=summ["camera"].get("timestamp_fps"), cameras={n: c["cam_id"] for n, c in cams.items()},
        frame_ids="camera frame index, identical for zed_left and zed_right (one side-by-side exposure)",
        source_session=S, recorded_host_start_us=meta["started_host_us"], stop_reason=summ.get("stop_reason"),
        taps=dict(open_pair_us=op, close_pair_us=cl, detector=det),
        glove=dict(sn=meta["sn"], profile=meta["profile"], topics=meta["topics"]),
        skeleton_joint_names=joint_names,
        skeleton_joint_order_note="wrist, thumb(cmc,mcp,ip,tip), index/middle/ring/pinky(mcp,pip,dip,tip) "
                                  "= the 21-joint OakInk/OpenPose order",
        verification=ver["verdict"], sync_tolerance_ms=meta["tolerance_ms"],
        counts=dict(corrupted_rgb=int(corrupted.sum()), **{f"missing_{key(n)}": int((~T[n]["ok"]).sum()) for n in topics}),
        unavailable=UNAVAILABLE, exported_at=time.strftime("%Y-%m-%d %H:%M:%S"))
    json.dump(info, open(f"{E}/sequence_info.json", "w"), indent=2)

    # ---------------- rebuild official index files from all accepted sequences
    seq_all, seq_status = [], []
    for p in sorted(glob.glob(f"{R}/extensions/wuji/*/sequence_info.json")):
        si = json.load(open(p))
        if not si.get("accepted"):
            continue
        fi = list(csv.DictReader(open(os.path.join(os.path.dirname(p), "frame_index.csv"))))
        seq_status.append(f"{si['seq_id']}/{si['ts']}")
        for r in fi:
            for cam_id in (0, 1):
                seq_all.append([f"{si['seq_id']}/{si['ts']}", SBJ_FLAG, int(r["frame"]), cam_id])
    json.dump(seq_all, open(f"{R}/image/anno/seq_all.json", "w"))
    json.dump(seq_status, open(f"{R}/image/anno/seq_status.json", "w"))
    for f in ("README.md", "oakink_wuji_loader.py"):            # dataset documentation + loader travel with the data
        shutil.copy2(f"{REPO}/dataset/{f}", f"{R}/{f}")
    print(json.dumps(dict(exported=E, images=img_dir, frames=N, seq_all_samples=len(seq_all), sequences=seq_status)))


if __name__ == "__main__":
    main()
