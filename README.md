# wuji-multimodal-grasp-dataset

Time-synchronized **tactile + hand-pose + stereo RGB** recordings of fine-motor laboratory grasps. The data come from a **Wuji tactile glove** (right hand) and a **ZED Mini** stereo camera, and are exported as an **extended OakInk-Image-style dataset**.

The repository contains the complete pipeline:
- glove and camera acquisition;
- a queue-based synchronizer inspired by ROS 2 [`message_filters`](https://github.com/ros2/message_filters/blob/rolling/doc/index.rst);
- automatic double-tap recording control;
- verification and visualization;
- export to the [OakInk](https://oakink.net/) image-dataset layout ([specification](https://github.com/oakink/OakInk/blob/main/docs/datasets.md));
- a dependency-light loader;
- a small sample of the recorded data.

![synchronized frame](docs/images/sample_frame_cap_pinch.png)

---

## 1. Overview and hardware setup

| Component | Details |
|---|---|
| Tactile glove | Wuji tactile glove, right hand, firmware 0.11.1. **744 tactile cells** (24×31 grid, 534 active) at **120 Hz**; palm IMU at ~800 Hz; host-computed **joint angles** (5×5) and **21-joint skeleton** at ~119 Hz from a participant-calibrated URDF hand model; wrist orientation (`tf`) at ~790 Hz |
| Glove link | Ethernet (UDP), gloves on a small switch, static `192.168.1.x` subnet; data via the Wuji CLI (`wuji sub <topic> --jsonl`) |
| Camera | Stereolabs ZED Mini over USB 3, read as a plain UVC/V4L2 device. **No ZED SDK or GPU needed.** Side-by-side stereo, recorded as 2 × 672×376 (VGA) at 30 fps with native V4L2 timestamps; factory calibration downloaded by serial |
| Host | Ubuntu 24.04 laptop, Python 3.12; no ROS, no root privileges |

Each trial follows one protocol: **two taps → the manipulation → two taps**. The four tasks recorded are:

| Trial | Object | OakInk intent | Action |
|---|---|---|---|
| `tube_pinch` | test tube (TUB001) | 0002 hold | Grasp the test tube with the index and middle fingers |
| `tube_placement` | test tube (TUB001) + rack (RCK001) | 0001 use | Place the test tube into the rack |
| `alcohol_lamp_open` | alcohol lamp (LMP001) | 0001 use | Remove the alcohol-lamp cap |
| `cap_pinch` | alcohol-lamp cap (CAP001) | 0002 hold | Grasp the cap with the index and middle fingers |

## Repository layout

```
wuji-multimodal-grasp-dataset/
├── README.md                 this file
├── CLAUDE.md                 guide for Claude Code sessions (setup, tests, rules)
├── requirements.txt / requirements-dev.txt
├── requirements.txt          Python dependencies (+ the Wuji CLI, installed separately)
├── paths.py                  default data / calibration locations (overridable by environment variables)
├── capture/
│   ├── record_sync.py        recorder: one `wuji sub` per topic + camera + synchronizer + auto-stop
│   ├── zed_camera.py         ZED Mini via V4L2: stereo split, native timestamps; live preview
│   ├── tap_detector.py       online/offline double-tap detector (palm IMU + tactile), state machine
│   ├── trial_workflow.py     interactive 4-trial workflow: start / stop / status → verify → export
│   └── trials.py             trial protocol, object ids, OakInk intent labels
├── synchronization/
│   └── sync_core.py          TopicCache (≈ message_filters.Cache) + CameraRefSynchronizer
├── calibration/
│   ├── README.md             Wuji hand-model calibration, ZED calibration
│   └── fetch_zed_calibration.py
├── processing/
│   ├── verify_session.py     checks, tap/video cross-check, figures, synced_preview.webm
│   ├── export_oakink.py      session → OakInk-Image-style dataset + Wuji extensions
│   ├── summarize_dataset.py  results table (docs/results.md)
│   └── make_sample_dataset.py  small anonymized subset (examples/sample_dataset)
├── visualization/
│   └── plot_frame.py         stereo + tactile + skeleton + joint angles for one frame
├── dataset/
│   ├── oakink_wuji_loader.py custom loader (numpy + OpenCV; ships with every dataset)
│   └── README.md             full dataset specification
├── examples/
│   ├── sample_dataset/       4 sequences × 4 frames × 2 cameras (9 MB), same format as the full dataset
│   └── load_sample.py
├── tests/test_core.py        hardware-free tests (synchronizer, tap detector, loader)
└── docs/                     synchronization.md, troubleshooting.md, results.md, ROADMAP.md, images/
```

## 2. Installation

```bash
git clone <this repository> && cd wuji-multimodal-grasp-dataset
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python tests/test_core.py            # hardware-free: synchronizer, tap detector, loader → 4× PASS
python examples/load_sample.py       # loads examples/sample_dataset
```

Recording also needs:
- **The Wuji CLI** (`wuji` on `PATH`): `wuji device list` should list the right glove as `reachable` (see [docs/troubleshooting.md](docs/troubleshooting.md) for the network setup).
- **A ZED Mini on USB 3:** `lsusb` must show `2b03:f682` and `/dev/video0` must exist. Your user needs camera access (seat ACL or the `video` group).

Data locations are set by environment variables (defaults in `paths.py`):

| Variable | Default | Contents |
|---|---|---|
| `WUJI_DATA_ROOT` | `./data` (git-ignored) | Root of everything below |
| `WUJI_SESSIONS` | `$WUJI_DATA_ROOT/sync_sessions` | Raw recordings |
| `WUJI_DATASET` | `$WUJI_DATA_ROOT/oakink_wuji` | Exported dataset |
| `ZED_CALIB_DIR` | `./calibration/zed` (git-ignored) | ZED factory calibration |

## 3. Wuji glove calibration

The joint angles and skeleton come from a **per-participant hand model**, calibrated once with the Wuji CLI. The full procedure is in [calibration/README.md](calibration/README.md).

```bash
wuji user create <name> --switch
wuji calib hand-model --handedness right      # guided poses → calibrated right_hand.urdf
export WUJI_USER=<name>                       # the recorder refuses to run without a calibrated, active profile
python calibration/fetch_zed_calibration.py   # ZED factory intrinsics/extrinsics → calibration/zed/SN<serial>.conf
```

For every session, the recorder stores:
- the profile name;
- the calibration state;
- the URDF path and sha256.

The exporter copies the URDF into the dataset (`extensions/wuji/<seq>/calib/right_hand.urdf`). URDFs and serial-specific calibration files are **not** committed.

## 4. Real-time synchronization

Full details: [docs/synchronization.md](docs/synchronization.md).

- **Per-topic queues (≈ `message_filters.Cache`).**
  - One `wuji sub --jsonl` process per topic: `tactile`, `hand_joint_angles`, `hand_skeleton`, `tf`, `imu_raw/palm`.
  - Each feeds a time-sorted `TopicCache` and writes the untouched message, with its host receive time, to `raw/<topic>.jsonl`.
- **A common clock.**
  - All streams are mapped to host `CLOCK_REALTIME` (epoch µs).
  - Wuji stamps are already on it, which is *verified* at start-up and over the whole run (receive − stamp ≈ +1 ms).
  - ZED frames use the native V4L2 `CLOCK_MONOTONIC` buffer stamp plus the realtime−monotonic offset, sampled every frame.
  - Original stamps are kept.
- **RGB frame as reference (≈ `ApproximateTimeSynchronizer`, with a fixed anchor).**
  - Each camera frame waits briefly (until every topic has a later sample, max 40 ms).
  - It then takes `argmin |t_sensor − t_camera|` from each queue.
  - Samples more than **10 ms** away are marked **missing**.
  - The result is one synchronized record per frame, with its original timestamps and signed sync errors.

## 5. Interactive recording and automatic stopping

```bash
export WUJI_USER=<name>
python capture/trial_workflow.py status        # completed / remaining / next action
python capture/trial_workflow.py start         # next trial; or --trial cap_pinch (retake)
python capture/trial_workflow.py stop          # manual fallback
```

1. `start` launches the recorder (ZED VGA, lossless PNG, the 5 glove topics) and prints `RECORDING STARTED`.
2. The participant **taps twice**, performs the action, and **taps twice**.
3. `capture/tap_detector.py` runs on the live streams:
   - **Tap:** a palm-IMU impact (high-pass |a|; rest noise ≈ 0.03 m/s², threshold ≥ 4 m/s²) confirmed by a tactile pressure rise within −60…+100 ms.
   - **Double tap:** two taps 0.15–1.0 s apart, of similar strength, with no tap in the 1.0 s before or the 0.6 s after.
   - **State machine:** `WAIT_OPEN → ACTION → TAIL`. The opening pair calibrates tap strength, and during the action only impacts ≥ 35% of it count. So grasp contacts (≈ 4 m/s²) can neither close nor break a pair; recorded taps were 18–103 m/s².
   - **Stop:** the recording ends **5 s after the closing double tap**.
4. After the stop:
   - the detector is re-run offline on the full streams;
   - the session is verified;
   - it is exported to the dataset;
   - the status of all trials is printed.

   A retake that passes replaces the earlier take in the dataset index; the earlier take stays on disk, marked superseded.

Every candidate impact, tap and decision is logged in `tap_events.jsonl`.

Other entry points:

```bash
python capture/zed_camera.py                                   # live stereo preview (q / Esc)
python capture/record_sync.py --camera zed:vga --duration 30   # plain synchronized recording
python capture/tap_detector.py <session>                       # offline tap re-detection
python processing/verify_session.py <session> --tap-hints t1,t2,t3,t4 --grasp t_start,t_end
python processing/export_oakink.py <session> --trial tube_pinch
```

## 6. Dataset structure and loading

The dataset is an **extended OakInk-Image-style dataset**:
- **OakInk-compatible parts:** the official directory names, sample naming `[seq_id]__[ts]__[sbj_flag]__[frame]__[cam_id]`, `seq_all.json`, `seq_status.json` and `anno/cam_intr`.
- **Wuji extensions:** all Wuji-specific data live under `extensions/wuji/`.

The complete field-by-field specification (units, coordinate frames, flags) is in [dataset/README.md](dataset/README.md).

```
oakink_wuji/
├── image/stream_release_v2/<seq_id>/<ts>/zed_left_<frame>.png, zed_right_<frame>.png
├── image/anno/seq_all.json · seq_status.json · cam_intr/<info_str>.pkl
└── extensions/wuji/<seq_id>__<ts>/
    ├── wuji_synced.npz        per frame: tactile (744), joint_angles (5×5), skeleton_xyz (21×3, m, wrist frame),
    │                          skeleton_quat, wrist_quat, IMU, original stamps, sync errors, valid / missing,
    │                          corrupted_rgb, phase (pre_tap / open_double_tap / action / close_double_tap / post_tap)
    ├── frame_index.csv · sequence_info.json (object / intent / action labels) · tactile_layout.json
    ├── calib/ cameras.json (K, distortion, T_c_w) · SN<serial>.conf · right_hand.urdf
    ├── raw/                   complete full-rate streams + tap events
    └── verify/                verification.json · sync_summary.png · taps.png · synced_preview.webm
```

- **seq_id:** `<object>_<intent>_<subject>`, e.g. `TUB001_0002_0000`.
- **Object ids:** local (not OakInk objects).
- **Intent codes:** OakInk's.

```python
from dataset.oakink_wuji_loader import OakInkWuji
ds = OakInkWuji("examples/sample_dataset")      # or $WUJI_DATASET
s = ds[0]                                        # one (frame, camera) sample, as listed in seq_all.json
s["image"], s["cam_intr"], s["cam_extr"]         # RGB 376×672×3, K 3×3, T_c_w 4×4
s["tactile"], s["joint_angles"], s["skeleton_xyz"], s["wrist_quat_wxyz"]
s["sync_error_ms"], s["valid"], s["phase"], s["corrupted_rgb"], s["action"]
z = ds.sequence(ds.sequences()[0])               # whole sequence as arrays
```

`python visualization/plot_frame.py examples/sample_dataset --index 0 --out frame.png` renders figures like the one above.

## 7. Results: the four recorded trials

All recorded on 2026-12-11 with one participant (right hand) and the ZED Mini at VGA 30 fps. Generated with `processing/summarize_dataset.py` ([docs/results.md](docs/results.md)).

| Trial | Sequence | Frames | Duration (s) | Camera fps | Dropped / corrupted frames | Tactile Hz (gaps) | Action frames | Stop | Min match rate | Tap offset tactile−video (ms) | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `tube_pinch` | `TUB001_0002_0000/2026-12-11-19-52-51` | 852 | 28.4 | 29.95 | 0 / 0 | 120.00 (0) | 502 | auto | 100.0% | +20 ± 3 | pass |
| `tube_placement` | `TUB001_0001_0000/2026-12-11-20-25-48` | 1565 | 52.2 | 29.95 | 0 / 0 | 119.94 (3) | 1143 | manual¹ | 100.0% | +19 ± 7 | pass |
| `alcohol_lamp_open` | `LMP001_0001_0000/2026-12-11-20-37-36` | 1386 | 46.2 | 29.95 | 0 / 0 | 120.00 (0) | 1032 | auto | 100.0% | −3 ± 23 | pass |
| `cap_pinch` | `CAP001_0002_0000/2026-12-11-20-40-35` | 844 | 28.1 | 29.95 | 0 / 0 | 119.90 (3) | 555 | auto | 100.0% | +2 ± 32 | pass |

**Totals:** 4,647 synchronized stereo frames (9,294 OakInk samples), about 155 s of recording, about 4 GB with lossless PNG.

¹ The live detector missed the opening taps of `tube_placement`: a tactile threshold had drifted too high, and it has since been capped. The recording was stopped manually. The offline pass recovered all four taps, and they were confirmed against the video.

A first `alcohol_lamp_open` take was stopped manually only 0.5 s after the closing taps. It was retaken and kept on disk as superseded.

## 8. Synchronization accuracy and data quality

| \|t_sensor − t_camera\| (ms) | `tactile` | `hand_joint_angles` | `hand_skeleton` | `tf` | `imu_raw/palm` |
|---|---|---|---|---|---|
| `tube_pinch` p95 / max | 3.96 / 4.16 | 3.96 / 6.11 | 3.97 / 6.23 | 0.88 / 1.29 | 0.88 / 1.29 |
| `tube_placement` p95 / max | 3.96 / 4.17 | 4.01 / 4.30 | 4.01 / 6.17 | 0.86 / 1.32 | 0.86 / 1.32 |
| `alcohol_lamp_open` p95 / max | 3.96 / 4.17 | 3.96 / 8.13 | 3.96 / 8.13 | 0.87 / 1.35 | 0.87 / 1.35 |
| `cap_pinch` p95 / max | 3.93 / 4.16 | 3.98 / 8.21 | 3.98 / 8.21 | 0.85 / 1.16 | 0.85 / 1.16 |
| mean error over trials | 2.06 | 2.07 | 2.07 | 0.35 | 0.35 |

- **Match rate:** 100% for every topic in every trial (tolerance 10 ms); no missing samples.
  - The ≤ 4.2 ms tactile errors are the expected quantization of 120 Hz sensors against a 29.95 fps camera, which is at most half a sensor period.
  - An offline recomputation agrees with the online choice on all frames but one (a late `tf` sample, still 0.94 ms from optimal).
- **Camera:** 0 dropped and 0 corrupted frames at VGA. Stamp intervals are 33.35–33.51 ms, except one 31.3 / 35.6 ms jitter pair in `tube_placement` (no frame lost). The monotonic→realtime offset drifts 14–38 µs per session.
- **Glove:** tactile at 119.9–120.0 Hz, ≤ 3 missing frames per trial; the SDK skips 0.2–0.3% of joint-angle/skeleton frames and about 1% of palm-IMU messages (sequence gaps); no NaN; skeleton bone lengths constant (< 0.0001 mm variation); quaternions unit-norm.
- **Physical alignment (taps):** the tactile impact follows the video contact frame by **+20 ± 3 ms** in the cleanest trial. Across trials the means are −3 to +20 ms, limited by the ±17 ms frame quantization. There is no measurable drift between the start and end taps.

## 9. Example visualizations

| | |
|---|---|
| ![synced preview](docs/images/synced_preview_frame_tube_pinch.jpg) | ![frame](docs/images/sample_frame_tube_pinch.png) |
| *Frame from `verify/synced_preview.webm`: left/right RGB, tactile 24×31, skeleton (two views), joint angles, per-topic sync error, phase labels.* | *`visualization/plot_frame.py` on the sample dataset.* |

![sync summary](docs/images/sync_summary_tube_pinch.png)
*`verify/sync_summary.png` (`tube_pinch`): tactile total and impact with the taps (red) and action window (green); per-finger joint flexion; thumb–index tip distance; camera frame intervals; sync-error histograms.*

![taps](docs/images/taps_tube_pinch.png)
*`verify/taps.png`: video motion in the auto-selected hand region vs tactile impact for each of the four taps.*

## 10. Current limitations

Remaining tasks and their priorities are listed in [docs/ROADMAP.md](docs/ROADMAP.md).

- **Unavailable OakInk annotations.**
  - **No MANO parameters** (`hand_pose`, `hand_shape`, `hand_tsl`, `anno/hand_v`, `general_info`): no MANO fit was done; the calibrated Wuji URDF hand model is provided instead.
  - **No object 6D poses** (`anno/obj_transf`) and **no object meshes** (`image/obj`): objects were not tracked or scanned.
  - **No camera-space hand joints** (`anno/hand_j`): the glove→camera (hand-eye) transform was not calibrated. Joints are given in the glove wrist frame only, and the wrist *position* is not measured. The `tf` translation is a fixed visualization offset; only its orientation is real.
  - So the official `oikit` loader cannot load the dataset; use `dataset/oakink_wuji_loader.py`.
- **Images:** raw, not rectified or undistorted; VGA only. Higher resolutions produced USB transfer corruption on the recording laptop. No depth; the ZED IMU is not recorded.
- **Timing:** the V4L2 stamp marks the start of the USB transfer, not mid-exposure. The combined camera/glove pipeline delay (about 20 ms) is measured but not compensated in the data.
- **Scale:** one participant, four tasks, one take each, so the dataset is a pilot, not a benchmark. There is no train/test split (`anno/split`).
- **Tap detection:** thresholds were tuned on one participant and a single table surface. Grasp contacts that land as hard as a tap during the action phase could end a recording early; the offline re-detection and the manual `stop` are the fallbacks.
- **Hardware assumptions:** the code assumes one right-hand Wuji glove, one ZED Mini, and Linux (V4L2, NetworkManager).

## References

- ROS 2 `message_filters`, `Cache` and `ApproximateTimeSynchronizer`: <https://github.com/ros2/message_filters/blob/rolling/doc/index.rst>
- L. Yang et al., *OakInk: A Large-scale Knowledge Repository for Understanding Hand-Object Interaction*, CVPR 2022. Project: <https://oakink.net/>; dataset format: <https://github.com/oakink/OakInk/blob/main/docs/datasets.md>
- Stereolabs `zed-opencv-native` (stereo calibration convention without the ZED SDK).

## License

No license has been chosen yet. Add one (e.g. MIT for the code, CC BY-NC 4.0 for the data) before making the repository public.
