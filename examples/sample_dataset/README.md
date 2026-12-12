# OakInk-style Wuji glove dataset (single participant, right hand)

This dataset is laid out like **OakInk-Image** (<https://github.com/oakink/OakInk/blob/main/docs/datasets.md>) and extended with **Wuji tactile-glove** data. Official OakInk folder and file names are used wherever an equivalent exists; everything Wuji-specific is under `extensions/wuji/`.

- **Recorded with:** `capture/trial_workflow.py` and `capture/record_sync.py` of the *wuji-multimodal-grasp-dataset* repository.
- **Synchronization:** a queue-based scheme modelled on ROS 2 `message_filters`: a `Cache` per topic, and every RGB frame used as the reference.

## Directory structure

```
oakink_wuji/
├── README.md                                  this file
├── oakink_wuji_loader.py                      minimal loader (numpy + opencv)
├── image/                                     ── OakInk-Image part ──
│   ├── stream_release_v2/<seq_id>/<ts>/
│   │   ├── zed_left_<frame>.png               left RGB  (cam_id 0), 672x376
│   │   └── zed_right_<frame>.png              right RGB (cam_id 1), same <frame> = same exposure
│   └── anno/
│       ├── seq_all.json                       [["<seq_id>/<ts>", sbj_flag, frame, cam_id], ...]  (accepted sequences)
│       ├── seq_status.json                    ["<seq_id>/<ts>", ...]
│       └── cam_intr/<seq_id>__<ts>__<sbj_flag>__<frame>__<cam_id>.pkl    3x3 K (float32, pixels)
└── extensions/wuji/<seq_id>__<ts>/            ── Wuji extension, one folder per sequence ──
    ├── sequence_info.json                     object / action labels, devices, taps, verdict, unavailable annotations
    ├── frame_index.csv                        per frame: images, phase, corrupted flag, per-topic status / stamp / sync error
    ├── wuji_synced.npz                        per-frame synchronized arrays (see below)
    ├── tactile_layout.json                    24x31 layout + valid-cell mask
    ├── calib/  cameras.json  SN<serial>.conf  right_hand.urdf
    ├── raw/                                   complete full-rate streams (hard links to the recording session)
    │   ├── tactile.jsonl  hand_joint_angles.jsonl  hand_skeleton.jsonl  tf.jsonl  imu_raw_palm.jsonl
    │   ├── camera_frames.jsonl  synced.jsonl  meta.json  summary.json  tap_events.jsonl
    └── verify/  verification.json  sync_summary.png  taps.png  synced_preview.webm
```

## Naming

| Item | Format |
|---|---|
| `seq_id` | `<object_id>_<intent_id>_<subject_id>`, as in OakInk `A01001_0001_0000` |
| `ts` | Local recording start time, `YYYY-mm-dd-HH-MM-SS` |
| `info_str` | `<seq_id>__<ts>__<sbj_flag>__<frame>__<cam_id>` (OakInk per-sample file name) |
| `sbj_flag` | Always 0 |
| `frame` | Camera frame index, identical for `zed_left` and `zed_right` |

| Trial | `object_id` (local, not an OakInk object) | `intent_id` (OakInk code) | Action label |
|---|---|---|---|
| `tube_pinch` | TUB001 test tube | 0002 hold | Grasp the test tube with the index and middle fingers |
| `tube_placement` | TUB001 test tube (+ RCK001 rack) | 0001 use | Place the test tube into the rack |
| `alcohol_lamp_open` | LMP001 alcohol lamp | 0001 use | Remove the alcohol lamp cap |
| `cap_pinch` | CAP001 alcohol lamp cap | 0002 hold | Grasp the cap with the index and middle fingers |

`subject_id` 0000 = the single participant. A re-recorded trial gets a new `ts`; only accepted sequences are listed in `seq_all.json`.

## `wuji_synced.npz`: one row per camera frame

| Key | Shape | Unit / meaning |
|---|---|---|
| `frame_idx`, `t_camera_us` | (N,) | Frame id; camera time = V4L2 capture stamp mapped to host `CLOCK_REALTIME` (epoch µs) |
| `tactile` | (N, 744) | Wuji normalized pressure (unitless). 24×31 row-major, index = row*31 + col; **-1 = no sensor** at that cell; NaN = sample missing |
| `joint_angles` | (N, 5, 5) | rad, fingers thumb..little × 5 joints, from the participant-calibrated Wuji hand model (`calib/right_hand.urdf`, not in the public sample) |
| `joint_confidence` | (N, 5) | 0..1 |
| `skeleton_xyz` | (N, 21, 3) | **metres, in the glove wrist frame `r_wrist`**. Joint order wrist, thumb cmc/mcp/ip/tip, index/middle/ring/pinky mcp/pip/dip/tip = OakInk/OpenPose order |
| `skeleton_quat_wxyz` | (N, 21, 4) | Joint orientations in `r_wrist` |
| `wrist_quat_wxyz` | (N, 4) | `waist → r_wrist` rotation from the glove IMU (`tf` topic). Orientation only: its translation is a fixed visualization offset, not a measured position |
| `imu_linear_acceleration`, `imu_angular_velocity` | (N, 3) | m/s², rad/s, palm IMU (`r_palm_imu_link`) |
| `<topic>_t_original_us` | (N,) | Original device stamp of the matched sample (-1 if missing) |
| `<topic>_sync_error_ms` | (N,) | t_sample − t_camera (NaN if missing) |
| `<topic>_valid` | (N,) | False = no sample within the tolerance → **missing** |
| `corrupted_rgb` | (N,) | True = frame damaged by a USB transfer error (green rows) |
| `phase` | (N,) | `pre_tap`, `open_double_tap`, `action`, `close_double_tap`, `post_tap` (or `unknown`), from the detected taps |

Topics: `tactile` (120 Hz), `hand_joint_angles` and `hand_skeleton` (~119 Hz), `tf` (~790 Hz), `imu_raw/palm` (~800 Hz).

Each frame takes the topic sample nearest to it (`argmin |t_sensor - t_camera|`); a sample more than **10 ms** away counts as missing. The full-rate streams are kept unchanged in `raw/*.jsonl`, as `{"host_rx_us": ..., "msg": <original Wuji message>}`.

## Coordinate systems

- **Cameras** (`calib/cameras.json`, also `image/anno/cam_intr`):
  - `cam_intr` K is in pixels for 672×376 (VGA).
  - `dist_k1_k2_p1_p2_k3` is OpenCV radial-tangential distortion.
  - `cam_extr` is T_c_w (4×4, metres), as OakInk's `general_info["cam_extr"]`.
  - **World = left camera optical frame** (x right, y down, z forward), so `zed_left` is the identity and `zed_right` = [R | t] from the ZED factory stereo calibration.
  - Images are **raw (not rectified or undistorted)**.
- **Hand:** the glove's `r_wrist` frame, metres. **There is no glove-to-camera transform**, so hand joints are not available in camera coordinates.

## Not available

| OakInk item | Status |
|---|---|
| `anno/hand_j` (21×3 joints in camera space) | Not provided: the glove-to-camera (hand-eye) calibration was not measured. Joints are given in the wrist frame instead (`skeleton_xyz`). |
| `anno/hand_v`, MANO `hand_pose` / `hand_shape` / `hand_tsl`, `general_info` | No MANO fit. The calibrated Wuji URDF hand model is provided instead. |
| `anno/obj_transf`, object 6D pose | No object tracking. |
| `image/obj/*.obj` object meshes | Not scanned. |
| `anno/split` | No train/test split. |

These folders are left out rather than filled with placeholders, so the official `oikit` loader will **not** load this dataset. Use `oakink_wuji_loader.py` instead.

## Loading

```python
import sys; sys.path.insert(0, "path/to/oakink_wuji")          # the loader ships with every dataset
from oakink_wuji_loader import OakInkWuji
ds = OakInkWuji("path/to/oakink_wuji")            # or examples/sample_dataset in the repository
s = ds[0]                       # one (frame, camera) sample, as listed in seq_all.json
s["image"]                      # HxWx3 RGB
s["tactile"]                    # 24x31 (-1 = no sensor)
s["skeleton_xyz"]               # 21x3 m, wrist frame
s["joint_angles"]               # 5x5 rad
s["sync_error_ms"]              # per topic
s["valid"]                      # per topic
z = ds.sequence(ds.sequences()[0])   # whole sequence as arrays (keys of wuji_synced.npz + info + cameras)
```

## Quality flags and verification

Each sequence has `verify/verification.json`, with checks on:
- stream rates, gaps and NaNs;
- an offline re-check of every match;
- corrupted frames;
- the tap-vs-video offset.

It also contains a pass/fail `verdict`. `sync_summary.png`, `taps.png` and `synced_preview.webm` show the synchronization visually.

A pipeline delay was measured on `tube_grasp_01`: the tactile impact of a tap arrives about **33 ± 14 ms after** the camera frame showing the contact. The data keep the raw clock relation; apply this shift yourself if you need physical-event alignment.
