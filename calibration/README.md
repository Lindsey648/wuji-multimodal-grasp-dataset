# Calibration

There are two calibrations: the **Wuji glove hand model** (per participant) and the **ZED Mini factory calibration** (per camera). Neither file is committed to Git (see `.gitignore`).

## 1. Wuji glove hand model (per participant)

The joint angles and the 21-joint skeleton are computed on the host by the Wuji SDK from a hand model. Calibrating it once per participant fits the model's link lengths to that person's hand, producing a calibrated URDF.

```bash
wuji user create <name> --switch          # one profile per participant
wuji calib hand-model --handedness right  # guided calibration (follow the on-screen poses)
wuji user list                            # the profile shows "calibrated: right"
wuji user show <name>                     # path of the calibrated right_hand.urdf
export WUJI_USER=<name>                   # the recorder refuses to start without it
```

`capture/record_sync.py` checks that `$WUJI_USER` is the **current** Wuji user and has a right-hand calibration. It writes the URDF path and sha256 into each session's `meta.json`, and the exporter copies the URDF into `extensions/wuji/<seq>/calib/right_hand.urdf`.

> The URDF describes the participant's hand geometry. Treat it as personal data. It is git-ignored and not part of `examples/sample_dataset`.

For tactile-model calibration, see `wuji calib tactile --help`. It is not needed for raw tactile values.

## 2. ZED Mini factory calibration (per camera)

```bash
python calibration/fetch_zed_calibration.py   # -> calibration/zed/SN<serial>.conf
```

The file contains:
- intrinsics and distortion for both eyes at every resolution (`[LEFT_CAM_VGA]`, …);
- the stereo extrinsics (`[STEREO]` Baseline / TY / TZ, and rotations RX / CV / RZ).

The exporter turns it into `calib/cameras.json` and per-sample `image/anno/cam_intr/*.pkl`:
- **World frame:** the left camera optical frame.
- **Right camera:** `cam_extr` = [R | t], with R = Rodrigues(RX, CV, RZ) and t = (−Baseline, TY, TZ) mm. This follows the Stereolabs `zed-opencv-native` convention.

## Not calibrated

**Glove → camera (hand-eye) transform.** Without it, hand joints are only available in the glove wrist frame, not in camera space (OakInk's `anno/hand_j`). See the main README, *Limitations*.
