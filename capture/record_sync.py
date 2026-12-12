#!/usr/bin/env python3
"""Record Wuji right-glove topics + RGB camera and synchronize them per camera frame.

    python capture/record_sync.py --camera zed:vga                       # ZED Mini stereo (V4L2) + glove
    python capture/record_sync.py --camera fake:30 --duration 30         # glove-only test (synthetic camera clock)
    python capture/record_sync.py --camera rtsp://<phone-ip>:8554/live   # any network stream

Stop with Ctrl+C, `touch <session>/STOP`, or --duration.  See README.md.
"""
import argparse
import hashlib
import json
import os
import shutil
import signal
import statistics
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
from capture.tap_detector import TapDetector  # noqa: E402
from paths import SESSIONS_DIR  # noqa: E402
from synchronization.sync_core import CameraRefSynchronizer, TopicCache, now_us  # noqa: E402

WUJI = shutil.which("wuji") or os.path.expanduser("~/.local/bin/wuji")
DEFAULT_TOPICS = ["tactile", "hand_joint_angles", "hand_skeleton", "tf"]
CLOCK_WARMUP_S = 2.0


def msg_stamp_us(topic, msg):
    if topic == "tf":                                   # tf has no header; stamp is per transform
        return msg["transforms"][0]["timestamp_us"]
    return msg["header"]["timestamp_us"]


def pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q / 100 * (len(xs) - 1))))]


# ---------------------------------------------------------------- Wuji topic reader (one `wuji sub` per topic)
class WujiTopic:
    """Runs `wuji sub <topic> --jsonl`, writes every message to raw/<topic>.jsonl with its host receive time,
    and feeds (t_common, msg) into the topic cache once the clock offset has been checked."""

    def __init__(self, topic, target, session, keep_s, on_msg=None):
        self.topic = topic
        self.on_msg = on_msg                            # optional callback(t_common_us, msg) (tap detector)
        self.cache = TopicCache(topic, keep_s)
        self.raw = open(f"{session}/raw/{topic.replace('/', '_')}.jsonl", "w")
        self.err = open(f"{session}/raw/{topic.replace('/', '_')}.stderr.log", "w")
        self.offset_us = None                           # t_common = t_original + offset_us
        self.rx_minus_stamp = []                        # clock check over the whole recording
        self.warm = []
        self.seq_prev = None
        self.seq_gaps = 0
        self.n = 0
        self.first_stamp = self.last_stamp = None
        self.proc = subprocess.Popen([WUJI, "sub", topic, *target, "--jsonl"], stdout=subprocess.PIPE,
                                     stderr=self.err, text=True, bufsize=1, start_new_session=True)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        for line in self.proc.stdout:
            rx = now_us()
            if not line.startswith("{"):
                continue
            line = line.rstrip("\n")
            self.raw.write(f'{{"host_rx_us":{rx},"msg":{line}}}\n')
            msg = json.loads(line)
            t0 = msg_stamp_us(self.topic, msg)
            self.n += 1
            self.first_stamp = self.first_stamp or t0
            self.last_stamp = t0
            seq = msg.get("header", {}).get("seq")
            if seq is not None and self.seq_prev is not None and seq > self.seq_prev + 1:
                self.seq_gaps += seq - self.seq_prev - 1
            self.seq_prev = seq if seq is not None else self.seq_prev
            d = rx - t0
            self.rx_minus_stamp.append(d)
            if self.offset_us is None:
                self.warm.append(d)
                continue
            self.cache.add(t0 + self.offset_us, msg)
            if self.on_msg:
                self.on_msg(t0 + self.offset_us, msg)

    def decide_offset(self, max_latency_ms):
        """Stamps should already be host epoch µs (Wuji SDK).  Accept offset 0 when host_rx - stamp is a small
        positive latency; otherwise map stamps onto the host clock using the minimum observed delay."""
        if not self.warm:
            self.offset_us = 0
            return dict(n=0, verdict="no messages during warm-up; offset 0 assumed")
        lo, med = min(self.warm), statistics.median(self.warm)
        if -2000 <= lo and med <= max_latency_ms * 1000:
            self.offset_us = 0
            verdict = "stamps on host clock (rx-stamp small and positive) -> offset 0"
        else:
            self.offset_us = lo
            verdict = f"stamps not on host clock -> offset = min(rx-stamp) = {lo} us"
        return dict(n=len(self.warm), rx_minus_stamp_min_us=lo, rx_minus_stamp_median_us=med,
                    offset_us=self.offset_us, verdict=verdict)

    def stop(self):
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGINT)
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
        self.thread.join(5)
        self.raw.close()
        self.err.close()


# ---------------------------------------------------------------- cameras
class Camera:
    """Base: produce (t_common_us, frame_index, bgr_image, extra) to on_frame."""

    def __init__(self, on_frame, latency_ms):
        self.on_frame, self.latency_us = on_frame, int(latency_ms * 1000)
        self.stop_ev = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.error = None

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_ev.set()
        self.thread.join(10)


class FakeCamera(Camera):
    """Synthetic camera on the host clock (no image sensor): used to test the glove side of the pipeline."""

    kind = "fake"

    def __init__(self, fps, *a):
        super().__init__(*a)
        self.fps = fps

    def _run(self):
        k, period, t_next = 0, 1.0 / self.fps, time.monotonic()
        while not self.stop_ev.is_set():
            t_next += period
            time.sleep(max(0.0, t_next - time.monotonic()))
            t = now_us()
            img = np.zeros((240, 320, 3), np.uint8)
            cv2.putText(img, f"FAKE {k} {t}", (8, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
            self.on_frame(t, k, img, dict(host_rx_us=t))
            k += 1


class AVCamera(Camera):
    """V4L2 device (/dev/videoN) or network stream (rtsp://, http://, srt://, udp://) through PyAV/FFmpeg.
    t_camera = host receive time - configured latency.  The stream PTS is stored too (original timestamp)."""

    kind = "pyav"

    def __init__(self, src, *a):
        super().__init__(*a)
        self.src = src

    def _run(self):
        import av
        try:
            opts = {"fflags": "nobuffer", "flags": "low_delay"}
            fmt = "v4l2" if self.src.startswith("/dev/video") else None
            c = av.open(self.src, format=fmt, options=opts, timeout=10)
            v = c.streams.video[0]
            for k, fr in enumerate(c.decode(v)):
                rx = now_us()
                if self.stop_ev.is_set():
                    break
                pts_s = float(fr.pts * fr.time_base) if fr.pts is not None else None
                self.on_frame(rx - self.latency_us, k, fr.to_ndarray(format="bgr24"),
                              dict(host_rx_us=rx, stream_pts_s=pts_s))
            c.close()
        except Exception as e:                           # noqa: BLE001  report and let the main loop stop
            self.error = repr(e)
            self.stop_ev.set()


class ZedCamera(Camera):
    """ZED Mini over V4L2 (no ZED SDK).  t_camera = native V4L2 buffer timestamp (CLOCK_MONOTONIC) mapped to
    CLOCK_REALTIME, minus --camera-latency-ms.  Emits {"left": img, "right": img}."""

    kind = "zed_v4l2"

    def __init__(self, mode, *a):
        super().__init__(*a)
        from capture.zed_camera import ZedV4L2
        self.zed = ZedV4L2(mode=mode)
        self.info = self.zed.info()

    def _run(self):
        k = 0
        try:
            while not self.stop_ev.is_set():
                ok, left, right, ts = self.zed.read()
                if not ok:
                    raise RuntimeError("ZED read failed")
                self.on_frame(ts["t_common_us"] - self.latency_us, k, dict(left=left, right=right), ts)
                k += 1
        except Exception as e:                           # noqa: BLE001
            self.error = repr(e)
            self.stop_ev.set()
        finally:
            self.zed.release()


# ---------------------------------------------------------------- main
def check_profile(user):
    out = subprocess.run([WUJI, "user", "list", "--json"], capture_output=True, text=True, timeout=20).stdout
    users = {u["name"]: u for u in json.loads(out)["users"]}
    u = users.get(user)
    if not u or not u.get("is_current") or not u.get("calibrated", {}).get("right"):
        sys.exit(f"Wuji user '{user}' must exist, be current and have a right-hand calibration "
                 f"(run: wuji user switch {user}).  Found: {json.dumps(u)}")
    reg = os.path.expanduser("~/.wuji/sdk/users")
    urdf = [os.path.join(r, f) for r, _, fs in os.walk(reg) for f in fs if f == "right_hand.urdf"]
    info = dict(user=user, calibrated=u["calibrated"])
    if len(urdf) == 1:
        info.update(right_hand_urdf=urdf[0], urdf_sha256=hashlib.sha256(open(urdf[0], "rb").read()).hexdigest())
    return info


def camera_report(cam_ts, n, dur_s):
    t = [x[0] for x in cam_ts]
    d = [b - a for a, b in zip(t, t[1:])]
    lat = [(r - c) / 1000 for c, r in cam_ts if r is not None]
    med = statistics.median(d) if d else None
    return dict(frames=n, fps=round(n / dur_s, 2) if dur_s else None,
                timestamp_fps=round((len(t) - 1) / ((t[-1] - t[0]) / 1e6), 3) if len(t) > 1 else None,
                frame_interval_ms=dict(min=min(d) / 1000, median=med / 1000, max=max(d) / 1000) if d else None,
                dropped_frames_est=sum(round(x / med) - 1 for x in d if x > 1.5 * med) if d else 0,
                host_rx_minus_timestamp_ms=dict(min=min(lat), p50=pct(lat, 50), p95=pct(lat, 95)) if lat else None)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--camera", default="fake:30", help="zed[:vga|720|1080|2k] (zed = vga) | fake:<fps> | /dev/videoN | rtsp://... | http://...")
    ap.add_argument("--camera-latency-ms", type=float, default=0.0,
                    help="known delay between exposure and the camera timestamp, subtracted from it (calibrate it!)")
    ap.add_argument("--sn", default=os.environ.get("WUJI_GLOVE_SN"),
                    help="glove serial number (default: $WUJI_GLOVE_SN, else the connected right-hand glove)")
    ap.add_argument("--user", default=os.environ.get("WUJI_USER"),
                    help="Wuji calibration profile (wuji user) that must be active (default: $WUJI_USER)")
    ap.add_argument("--topics", default=",".join(DEFAULT_TOPICS))
    ap.add_argument("--tolerance-ms", type=float, default=10.0, help="max |t_sensor - t_camera| for a match")
    ap.add_argument("--max-wait-ms", type=float, default=40.0, help="how long a frame waits for later samples")
    ap.add_argument("--max-latency-ms", type=float, default=50.0, help="clock check: max plausible rx-stamp")
    ap.add_argument("--duration", type=float, default=0, help="seconds (0 = until Ctrl+C / STOP file)")
    ap.add_argument("--jpeg-quality", type=int, default=92)
    ap.add_argument("--out", default=SESSIONS_DIR)
    ap.add_argument("--label", default="right_glove")
    ap.add_argument("--image-format", default="jpg", choices=["jpg", "png"], help="png = lossless (OakInk style)")
    ap.add_argument("--auto-stop-taps", action="store_true",
                    help="detect the opening and closing double tap (palm IMU + tactile) and stop --tail-s after the "
                         "closing one; Ctrl+C / STOP file still work")
    ap.add_argument("--tail-s", type=float, default=5.0)
    a = ap.parse_args()

    if not a.user:
        sys.exit("set the calibrated Wuji profile with --user NAME or WUJI_USER=NAME (see calibration/README.md)")
    profile = check_profile(a.user)
    if not a.sn:                                         # resolve the connected right-hand glove
        out = subprocess.run([WUJI, "device", "list", "--json"], capture_output=True, text=True, timeout=30).stdout
        right = [d for d in json.loads(out or '{"devices": []}')["devices"]
                 if d.get("device_type") == "wuji_glove" and d.get("handedness") == "right"]
        if len(right) != 1:
            sys.exit(f"expected exactly one right-hand Wuji glove, found {len(right)}; pass --sn")
        a.sn = right[0]["sn"]
    target = ["--sn", a.sn]
    session = f"{a.out}/{time.strftime('%Y%m%d_%H%M%S')}_{a.label}"
    os.makedirs(f"{session}/raw", exist_ok=True)
    print("session:", session, flush=True)

    stop_ev = threading.Event()
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: stop_ev.set())

    topics = [t for t in a.topics.split(",") if t]
    det = None
    if a.auto_stop_taps:
        if "imu_raw/palm" not in topics:
            topics.append("imu_raw/palm")
        if "tactile" not in topics:
            topics.append("tactile")
        ev_f = open(f"{session}/tap_events.jsonl", "w")
        ev_lock = threading.Lock()

        def ev_log(d):
            d["host_us"] = now_us()
            with ev_lock:
                ev_f.write(json.dumps(d) + "\n")
                ev_f.flush()
            if d["event"] in ("tap", "OPEN_DOUBLE_TAP", "CLOSE_DOUBLE_TAP"):
                print("DETECTOR", json.dumps(d), flush=True)

        det = TapDetector(log=ev_log, tail_s=a.tail_s)
    hooks = {}
    if det:
        hooks["tactile"] = lambda t, m: det.add_tactile(t, m["data"])
        hooks["imu_raw/palm"] = lambda t, m: det.add_imu(t, m["linear_acceleration"]["x"], m["linear_acceleration"]["y"],
                                                          m["linear_acceleration"]["z"])
    readers = {t: WujiTopic(t, target, session, keep_s=3.0, on_msg=hooks.get(t)) for t in topics}

    # --- clock check (warm-up) before the camera starts
    time.sleep(CLOCK_WARMUP_S)
    clock = {t: r.decide_offset(a.max_latency_ms) for t, r in readers.items()}
    for t, c in clock.items():
        print(f"clock {t:18s} {c}", flush=True)

    # --- outputs
    synced = open(f"{session}/synced.jsonl", "w")
    cam_log = open(f"{session}/raw/camera_frames.jsonl", "w")   # every frame, synced or not
    cam_ts = []
    pool = ThreadPoolExecutor(4)
    write_lock = threading.Lock()

    def on_sample(s):
        row = dict(frame_idx=s["frame"]["idx"], image=s["frame"]["image"], t_camera_us=s["t_camera_us"],
                   camera=s["frame"]["extra"], topics={})
        for name, v in s["topics"].items():
            if v["status"] == "ok":
                msg = v["msg"]
                row["topics"][name] = dict(status="ok", t_common_us=v["t_common_us"],
                                           t_original_us=msg_stamp_us(name, msg),
                                           sync_error_ms=v["sync_error_us"] / 1000, data=msg)
            else:
                e = v["nearest_error_us"]
                row["topics"][name] = dict(status="missing", nearest_error_ms=None if e is None else e / 1000)
        with write_lock:
            synced.write(json.dumps(row) + "\n")

    sync = CameraRefSynchronizer({t: r.cache for t, r in readers.items()}, a.tolerance_ms, a.max_wait_ms,
                                 on_sample)
    sync.start()

    def on_frame(t_cam, k, img, extra):
        imgs = img if isinstance(img, dict) else {"rgb": img}           # stereo: {"left":..., "right":...}
        rel = {}
        for eye, im in imgs.items():
            rel[eye] = f"frames/{eye}/{k:06d}.{a.image_format}"
            pool.submit(cv2.imwrite, f"{session}/{rel[eye]}", im, img_params)
        cam_log.write(json.dumps(dict(frame_idx=k, t_camera_us=t_cam, images=rel, **extra)) + "\n")
        cam_ts.append((t_cam, extra.get("host_rx_us")))
        sync.push_frame(t_cam, dict(idx=k, image=rel, extra=extra))

    img_params = [cv2.IMWRITE_PNG_COMPRESSION, 1] if a.image_format == "png" else [cv2.IMWRITE_JPEG_QUALITY, a.jpeg_quality]
    cam_info = {}
    if a.camera.startswith("fake:"):
        cam = FakeCamera(float(a.camera.split(":")[1]), on_frame, a.camera_latency_ms)
    elif a.camera.split(":")[0] == "zed":
        cam = ZedCamera(a.camera.split(":")[1] if ":" in a.camera else "vga", on_frame, a.camera_latency_ms)
        cam_info = cam.info
        if cam_info.get("calibration_file"):                             # keep the factory calibration
            os.makedirs(f"{session}/calib", exist_ok=True)
            shutil.copy2(cam_info["calibration_file"], f"{session}/calib/")
    else:
        cam = AVCamera(a.camera, on_frame, a.camera_latency_ms)
    for eye in (["left", "right"] if a.camera.startswith("zed") else ["rgb"]):
        os.makedirs(f"{session}/frames/{eye}", exist_ok=True)

    meta = dict(started_host_us=now_us(), argv=sys.argv, sn=a.sn, wuji_cli=WUJI, profile=profile, topics=topics,
                camera=dict(source=a.camera, kind=cam.kind, latency_ms=a.camera_latency_ms, **cam_info),
                common_clock="host CLOCK_REALTIME, Unix epoch microseconds",
                tolerance_ms=a.tolerance_ms, max_wait_ms=a.max_wait_ms, clock_check_warmup=clock)
    json.dump(meta, open(f"{session}/meta.json", "w"), indent=2)

    cam.start()
    t_start = time.monotonic()
    print(f"RECORDING_STARTED {session} host_us={now_us()}", flush=True)
    stop_reason = "signal"
    while not stop_ev.is_set():
        if os.path.exists(f"{session}/STOP"):
            stop_reason = "stop_file"
            break
        if a.duration and time.monotonic() - t_start >= a.duration:
            stop_reason = "duration"
            break
        if det and det.stop_at_us and now_us() >= det.stop_at_us:
            stop_reason = "auto_close_double_tap"
            break
        if cam.stop_ev.is_set():                         # camera failed / stream ended
            stop_reason = "camera_error"
            break
        time.sleep(0.05)
    print(f"RECORDING_STOPPING reason={stop_reason}", flush=True)

    # --- shutdown: camera first, let pending frames finish matching, then the sensor readers
    cam.stop()
    dur_s = time.monotonic() - t_start                  # recording time (camera running), excludes shutdown
    sync.stop()
    for r in readers.values():
        r.stop()
    pool.shutdown()
    synced.close()
    cam_log.close()

    # --- report
    cam_n = sync.n_frames
    rep = dict(session=session, duration_s=round(dur_s, 2), camera_error=cam.error, stop_reason=stop_reason,
               tap_detector=det.summary() if det else None,
               camera=camera_report(cam_ts, cam_n, dur_s),
               sync_wait_ms=dict(p50=(pct(sync.wait_us, 50) or 0) / 1000, p95=(pct(sync.wait_us, 95) or 0) / 1000),
               topics={})
    for t, r in readers.items():
        st = sync.stats[t]
        span = (r.last_stamp - r.first_stamp) / 1e6 if r.n > 1 else 0
        d = r.rx_minus_stamp
        err = st["abs_err_us"]
        rep["topics"][t] = dict(
            raw_messages=r.n, raw_rate_hz=round((r.n - 1) / span, 2) if span else None,
            seq_gaps_dropped=r.seq_gaps, out_of_order=r.cache.n_out_of_order,
            clock=dict(offset_us=r.offset_us, rx_minus_stamp_ms_min=(min(d) / 1000) if d else None,
                       p50=(pct(d, 50) or 0) / 1000, p95=(pct(d, 95) or 0) / 1000),
            matched=st["matched"], missing=st["missing"],
            match_rate=round(st["matched"] / cam_n, 4) if cam_n else None,
            abs_sync_error_ms=dict(mean=round(sum(err) / len(err) / 1000, 3) if err else None,
                                   p50=(pct(err, 50) or 0) / 1000, p95=(pct(err, 95) or 0) / 1000,
                                   max=(max(err) / 1000) if err else None))
    json.dump(rep, open(f"{session}/summary.json", "w"), indent=2)
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
