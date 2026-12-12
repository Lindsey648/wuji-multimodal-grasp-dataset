#!/usr/bin/env python3
"""Interactive 4-trial recording workflow (ZED Mini VGA + Wuji right glove) -> OakInk-style dataset.

    python capture/trial_workflow.py status                 # completed / remaining / next action
    python capture/trial_workflow.py start [--trial NAME]   # record the next (or given) trial, then verify + export
    python capture/trial_workflow.py stop                   # manual stop of the running trial (fallback)

Requires WUJI_USER (calibrated Wuji profile); outputs go to $WUJI_SESSIONS and $WUJI_DATASET (see paths.py).

`start` records until the closing double tap is detected (+5 s), or until `stop`.
Afterwards it verifies the session, exports it to data/oakink_wuji/ and prints what to do next.
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import time

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
from capture.trials import DESC, ORDER  # noqa: E402
from paths import DATASET_DIR, REPO  # noqa: E402

PY = sys.executable
ROOT = DATASET_DIR
STATE = f"{ROOT}/workflow_state.json"
SCRIPTS = dict(record=f"{REPO}/capture/record_sync.py", taps=f"{REPO}/capture/tap_detector.py",
               verify=f"{REPO}/processing/verify_session.py", export=f"{REPO}/processing/export_oakink.py")


def load_state():
    if os.path.exists(STATE):
        return json.load(open(STATE))
    return dict(order=ORDER, completed={}, attempts=[], active=None)


def save_state(s):
    os.makedirs(ROOT, exist_ok=True)
    tmp = STATE + ".tmp"
    json.dump(s, open(tmp, "w"), indent=2)
    os.replace(tmp, STATE)


def status_text(s):
    done = [t for t in ORDER if t in s["completed"]]
    rem = [t for t in ORDER if t not in s["completed"]]
    lines = [f"COMPLETED ({len(done)}/4): " + (", ".join(done) or "none"),
             f"REMAINING ({len(rem)}/4): " + (", ".join(rem) or "none")]
    if rem:
        lines.append(f"NEXT: {rem[0]} -> {DESC[rem[0]]}.  Type \"start\" when ready.")
    else:
        lines.append("ALL 4 TRIALS DONE.")
    return "\n".join(lines)


def cmd_status(_):
    print(status_text(load_state()))


def cmd_stop(_):
    s = load_state()
    if not s.get("active"):
        print("no active recording")
        return
    open(f"{s['active']['session']}/STOP", "w").close()
    print("STOP requested for", s["active"]["trial"], s["active"]["session"])


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def cmd_start(a):
    s = load_state()
    if s.get("active"):
        sess = s["active"]["session"]
        if sess and not os.path.exists(f"{sess}/summary.json") and os.path.exists(f"{sess}/meta.json"):
            sys.exit(f"a recording seems active: {s['active']}")
    trial = a.trial or next((t for t in ORDER if t not in s["completed"]), None)
    if trial is None:
        print(status_text(s))
        return
    print(f"PREPARING trial={trial}: {DESC[trial]}", flush=True)
    cmd = [PY, SCRIPTS["record"], "--camera", "zed:vga", "--image-format", "png", "--auto-stop-taps",
           "--tail-s", str(a.tail_s), "--label", trial]
    if a.max_duration:
        cmd += ["--duration", str(a.max_duration)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    session = None
    log_lines = []
    for line in proc.stdout:
        log_lines.append(line)
        if line.startswith("session:"):
            session = line.split(":", 1)[1].strip()
            s["active"] = dict(trial=trial, session=session, started=time.strftime("%H:%M:%S"))
            save_state(s)
        elif line.startswith("RECORDING_STARTED"):
            print(f"RECORDING STARTED trial={trial} session={session}\n"
                  f"  -> tap twice, {DESC[trial]}, then tap twice. Recording stops 5 s after the closing taps.", flush=True)
        elif line.startswith("DETECTOR"):
            d = json.loads(line.split(" ", 1)[1])
            if d["event"] in ("OPEN_DOUBLE_TAP", "CLOSE_DOUBLE_TAP"):
                print(f"{d['event']} detected", flush=True)
            else:
                print(f"tap (imu {d.get('imu_hp')} m/s2, tactile rise {d.get('tactile_rise')})", flush=True)
        elif line.startswith("RECORDING_STOPPING"):
            print(line.strip(), flush=True)
        elif line.startswith("clock "):
            pass
    rc = proc.wait()
    open(f"{session}/recorder_stdout.log", "w").writelines(log_lines) if session else None
    if rc != 0 or not session or not os.path.exists(f"{session}/summary.json"):
        s["active"] = None
        save_state(s)
        print("RECORDING FAILED (rc=%s). Last output:\n%s" % (rc, "".join(log_lines[-20:])))
        sys.exit(1)
    summ = json.load(open(f"{session}/summary.json"))
    det = summ.get("tap_detector") or {}
    # re-run the detector offline on the complete raw streams (current thresholds); prefer it when it finds more
    rc_, out_, err_ = run([PY, SCRIPTS["taps"], session])
    if rc_ == 0 and os.path.exists(f"{session}/tap_events_offline.json"):
        off = json.load(open(f"{session}/tap_events_offline.json"))["summary"]
        n_on = sum(1 for k in ("open_pair_us", "close_pair_us") if det.get(k))
        n_off = sum(1 for k in ("open_pair_us", "close_pair_us") if off.get(k))
        if n_off >= n_on:
            if (off.get("open_pair_us"), off.get("close_pair_us")) != (det.get("open_pair_us"), det.get("close_pair_us")):
                print("NOTE: offline tap re-detection differs from the live detector; using offline result", flush=True)
            det = off
    else:
        print("offline tap replay failed:", err_[-500:], flush=True)

    # ---- verify (taps relative to first camera frame)
    t_cam0 = json.loads(open(f"{session}/raw/camera_frames.jsonl").readline())["t_camera_us"]
    rel = lambda t: (t - t_cam0) / 1e6  # noqa: E731
    pairs = [p for p in (det.get("open_pair_us"), det.get("close_pair_us")) if p]
    hints = [rel(t) for p in pairs for t in p]
    vcmd = [PY, SCRIPTS["verify"], session]
    if hints:
        vcmd += ["--tap-hints", ",".join(f"{h:.3f}" for h in hints)]
    if len(pairs) == 2:
        vcmd += ["--grasp", f"{rel(pairs[0][1]) + 0.15:.3f},{rel(pairs[1][0]) - 0.15:.3f}"]
    print("VERIFYING ...", flush=True)
    rc, out, err = run(vcmd)
    if rc != 0:
        print("VERIFY FAILED:", err[-2000:])
    ver = json.load(open(f"{session}/verify/verification.json")) if os.path.exists(f"{session}/verify/verification.json") else {}
    verdict = ver.get("verdict", dict(passed=False, failures=["verification crashed"], warnings=[]))
    accepted = bool(verdict.get("passed"))

    # ---- a retake that passes supersedes the previously accepted take (kept on disk, removed from seq_all)
    prev = s["completed"].get(trial)
    if accepted and prev and prev.get("export") and os.path.exists(f"{prev['export']}/sequence_info.json"):
        pi = json.load(open(f"{prev['export']}/sequence_info.json"))
        pi["accepted"] = False
        pi["superseded_by_session"] = session
        json.dump(pi, open(f"{prev['export']}/sequence_info.json", "w"), indent=2)
        print(f"RETAKE: previous take {prev['export']} kept but marked superseded", flush=True)

    # ---- export
    print("EXPORTING ...", flush=True)
    ecmd = [PY, SCRIPTS["export"], session, "--trial", trial, "--root", ROOT] + ([] if accepted else ["--not-accepted"])
    rc, out, err = run(ecmd)
    export = json.loads(out.strip().splitlines()[-1]) if rc == 0 and out.strip() else dict(error=err[-2000:])
    if "error" in export:
        print("EXPORT FAILED:\n" + export["error"], flush=True)

    att = dict(trial=trial, session=session, stop_reason=summ.get("stop_reason"), accepted=accepted,
               duration_s=summ.get("duration_s"), frames=summ["camera"]["frames"],
               open_pair_s=[round(rel(t), 3) for t in det["open_pair_us"]] if det.get("open_pair_us") else None,
               close_pair_s=[round(rel(t), 3) for t in det["close_pair_us"]] if det.get("close_pair_us") else None,
               verdict=verdict, export=export.get("exported"), finished=time.strftime("%Y-%m-%d %H:%M:%S"))
    s["attempts"].append(att)
    if accepted:
        s["completed"][trial] = att
    s["active"] = None
    save_state(s)

    # ---- report
    taps = ver.get("taps", {})
    print("\n=== TRIAL REPORT ===")
    print(json.dumps(dict(trial=trial, accepted=accepted, stop_reason=att["stop_reason"], duration_s=att["duration_s"],
                          frames=att["frames"], open_taps_s=att["open_pair_s"], close_taps_s=att["close_pair_s"],
                          verdict=verdict,
                          corrupted_rgb=ver.get("checks", {}).get("camera", {}).get("green_line_corrupted_frames", {}).get("either"),
                          match_rate={k: v["match_rate"] for k, v in ver.get("checks", {}).get("synchronization", {}).get("topics", {}).items()},
                          abs_sync_err_p95_ms={k: round(v["abs_error_ms"]["p95"], 2) for k, v in ver.get("checks", {}).get("synchronization", {}).get("topics", {}).items()},
                          tap_offset_ms=taps.get("tactile_peak_minus_video_ms"),
                          export=att["export"]), indent=1))
    if not accepted:
        print(f"TRIAL NOT ACCEPTED -> it stays in the remaining list; raw data kept in {session}")
    print(status_text(s))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("status").set_defaults(f=cmd_status)
    sp.add_parser("stop").set_defaults(f=cmd_stop)
    st = sp.add_parser("start")
    st.add_argument("--trial", choices=ORDER)
    st.add_argument("--tail-s", type=float, default=5.0)
    st.add_argument("--max-duration", type=float, default=0, help="safety limit in s (0 = none)")
    st.set_defaults(f=cmd_start)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
