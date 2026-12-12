"""Repository-wide default locations. Override with environment variables; nothing here is user-specific.

    WUJI_DATA_ROOT   root for recordings and the exported dataset   (default: <repo>/data, git-ignored)
    WUJI_SESSIONS    raw realtime_sync sessions                       (default: $WUJI_DATA_ROOT/sync_sessions)
    WUJI_DATASET     OakInk-style dataset                             (default: $WUJI_DATA_ROOT/oakink_wuji)
    ZED_CALIB_DIR    ZED factory calibration files SN<serial>.conf    (default: <repo>/calibration/zed, git-ignored)
"""
import os

REPO = os.path.dirname(os.path.abspath(__file__))
DATA_ROOT = os.environ.get("WUJI_DATA_ROOT", os.path.join(REPO, "data"))
SESSIONS_DIR = os.environ.get("WUJI_SESSIONS", os.path.join(DATA_ROOT, "sync_sessions"))
DATASET_DIR = os.environ.get("WUJI_DATASET", os.environ.get("OAKINK_WUJI_ROOT", os.path.join(DATA_ROOT, "oakink_wuji")))
ZED_CALIB_DIR = os.environ.get("ZED_CALIB_DIR", os.path.join(REPO, "calibration", "zed"))
