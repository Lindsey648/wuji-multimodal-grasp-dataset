# CLAUDE.md: guide for Claude Code sessions (local or cloud)

Multimodal grasp-dataset pipeline:
- **Inputs:** a Wuji tactile/kinematic data glove (right hand) and a ZED Mini stereo camera, recorded with real-time synchronization.
- **Output:** an OakInk-Image-style dataset with Wuji extensions.

Start with `README.md`. Then read `docs/ROADMAP.md` for the remaining tasks, the open limitations and the handoff state.

## Environment

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
# Headless machine (cloud container, CI) without libGL: use the headless OpenCV build instead
pip uninstall -y opencv-python && pip install "opencv-python-headless>=4.9"
```

Python 3.10+ (developed with 3.12).

## Verify changes (hardware-free)

```bash
python -m pytest -q tests              # 4 tests: cache, camera-reference sync, tap detector self-test, loader
python examples/load_sample.py         # loads examples/sample_dataset (4 sequences x 4 frames)
```

Run both before every commit. They need no glove, camera, network or raw data.

## What a cloud session can and cannot do

**Can:**
- edit and test the pure-Python parts: `synchronization/`, `capture/tap_detector.py`, `dataset/`, `processing/`, `visualization/`;
- extend the docs;
- add tests and fixtures.

**Cannot:**
- run anything that touches hardware: `capture/record_sync.py`, `capture/trial_workflow.py`, live `wuji sub`, or the ZED V4L2 capture;
- use the Wuji CLI (it is not pip-installable);
- use the full raw recordings or the full ~4 GB dataset. They live only on the lab workstation and are excluded from Git on purpose.

Hardware validation must be done locally; say so in the PR description.

## Repository rules

- **Never commit:** `data/`, `*.zip`, `calibration/zed/*.conf`, `*.urdf`, virtual environments, logs or `STOP` files. `.gitignore` enforces this.
- **Sample data:** only `examples/sample_dataset/` is versioned. Keep it small (currently about 9 MB) and free of personal names. Regenerate it with `processing/make_sample_dataset.py`.
- **Paths:** resolve them through `paths.py` (env vars `WUJI_DATA_ROOT`, `WUJI_SESSIONS`, `WUJI_DATASET`). Never hard-code absolute paths.
- **Licence:** still undecided. Don't add a LICENSE file unless the owner asks.
- **Copied loader:** `dataset/oakink_wuji_loader.py` is also copied into `examples/sample_dataset/` (the dataset ships its own loader). Keep the two identical.
- **Dataset format:** layout changes must stay OakInk-compatible (`image/stream_release_v2`, `image/anno/...`). Wuji-specific data goes under `extensions/wuji/`. Update `dataset/README.md` to match.
