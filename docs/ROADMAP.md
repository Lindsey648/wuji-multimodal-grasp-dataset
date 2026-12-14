# Roadmap, open limitations and handoff state

Last updated: 2026-12-14.

## Current state

- **Pipeline:** complete and validated on hardware. It covers capture, real-time synchronization, the double-tap start/stop workflow, verification and the OakInk-style export.
- **Recorded trials:** 4, one participant, one accepted take each, all passing verification.

| Trial | Frames | Stop |
|---|---|---|
| tube_pinch | 852 | auto |
| tube_placement | 1565 | manual |
| alcohol_lamp_open | 1386 | auto (retake) |
| cap_pinch | 844 | auto |

- **Quality:** 100 % topic match and 0 corrupted frames in every trial. Sync error p95 is about 4 ms for tactile, joints and skeleton, and under 1 ms for wrist orientation and IMU. See `docs/results.md`.
- **Data location:** the full dataset (~4 GB) and the raw sessions (~6 GB) exist **only on the lab workstation**. They are not in Git and have **no off-site backup yet** (see task D1).
- **In the repository:** `examples/sample_dataset/` (4 sequences × 4 frames) is the only data in Git.

## Remaining tasks

Priority: **P1** next, **P2** important, **P3** nice to have.

**HW** means the task needs the lab hardware or the raw data. Every other task can be done in a cloud session.

### Software quality (cloud-friendly)

| ID | P | Task | Notes |
|---|---|---|---|
| S1 | P1 | **CI:** GitHub Actions that runs `pytest` and `examples/load_sample.py` on Ubuntu with `opencv-python-headless` | No CI exists yet. |
| S2 | P1 | **Synthetic raw-session fixture** (tiny `raw/*.jsonl` + a few frames) so that `processing/verify_session.py` and `processing/export_oakink.py` are tested end to end | Only the synchronizer, the tap detector and the loader are tested now. The fixture format must match what `capture/record_sync.py` writes; read that file for the schema. |
| S3 | P2 | Make the `opencv-python` / `-headless` choice explicit (extras or a separate requirements file) | Desktop capture needs highgui; CI and the cloud need headless. |
| S4 | P2 | Tests for `processing/summarize_dataset.py` and `visualization/plot_frame.py` on the sample dataset | |
| S5 | P3 | Packaging (`pyproject.toml`) so the loader is pip-installable | |
| S6 | P3 | Type hints and docstrings across `processing/` | |

### Dataset and annotation

| ID | P | Task | Notes |
|---|---|---|---|
| A1 | P1 | **Hand-eye calibration** (glove wrist → ZED left camera) to produce camera-space `anno/hand_j` and the 2D projections | **HW.** The wrist position is not measured: the `tf` translation is a fixed visualization offset, and only its orientation is real. A position source is needed, e.g. markers, AprilTag on the wrist, or a stereo-based estimate. |
| A2 | P2 | Rectification and undistortion of the stereo pairs with the factory calibration; optional stereo depth | Cloud work on the sample; full run on the workstation. The calibration format is in `calibration/README.md`. |
| A3 | P2 | Compensate the measured camera/glove pipeline delay (~20 ms) as an optional loader setting | See `docs/synchronization.md`. Keep the raw clock relation in the files. |
| A4 | P2 | MANO fit from the 21-joint skeleton plus the calibrated hand model, to add `hand_pose`, `hand_shape` and `hand_tsl` | Without A1 the fit stays in the wrist frame. |
| A5 | P3 | Object 6D pose and meshes (`anno/obj_transf`, `image/obj`) | **HW:** object scanning and tracking. |
| A6 | P3 | Compatibility shim for the official `oikit` loader | Depends on A1, A4 and A5. |
| A7 | P3 | Train/test split (`anno/split`) once there are more takes | |

### Data collection (local hardware)

| ID | P | Task | Notes |
|---|---|---|---|
| D1 | P1 | **Back up the raw sessions and the full dataset off the workstation** (lab storage, Zenodo, Hugging Face, ...) | **HW.** It is currently a single copy. |
| D2 | P2 | More participants and repeated takes per task | **HW.** Tap thresholds were tuned on one participant and one table surface. Re-check `capture/tap_detector.py` on new data. |
| D3 | P2 | Higher camera resolution (720p/1080p) | **HW.** Blocked by USB transfer corruption on the current laptop. Try another USB 3 port or cable, or a desktop. |
| D4 | P3 | Left-hand glove and bimanual support | The code assumes one right-hand glove. |
| D5 | P3 | Record the ZED IMU | It needs the ZED SDK or HID access. |

### Project

| ID | P | Task |
|---|---|---|
| P1 | P2 | Choose a licence. It is deliberately undecided; ask the owner. |
| P2 | P3 | Dataset DOI and a citation file (`CITATION.cff`) once the full data is hosted. |

## Current limitations

See `README.md`, section 10. In short:
- **Missing OakInk annotations:** no MANO parameters, no object pose or mesh, no camera-space joints.
- **Images:** raw VGA, not rectified, no depth.
- **Timing:** stamps are taken at the start of the USB transfer; the ~20 ms delay is not compensated.
- **Scale:** a pilot (1 participant, 4 tasks, 1 take each).
- **Hardware assumptions:** Linux only, one right-hand glove and one ZED Mini.

## Environment notes for hardware sessions (not needed in the cloud)

- **Gloves:** stream over UDP on a static subnet. See `docs/troubleshooting.md`; the host profile is user-owned and in memory only.
- **ZED Mini:** read as a plain UVC camera, so no SDK or GPU is needed. Use VGA mode.
- **Wuji hand-model calibration:** personal. `.urdf` files are never committed.
