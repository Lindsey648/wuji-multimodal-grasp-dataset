#!/usr/bin/env python3
"""Verify a realtime_sync session and render a synchronized visualization.

    python processing/verify_session.py <session_dir> --tap-hints 33.58,34.09,47.06,47.41 --grasp 36.0,45.5 [--out DIR]

Times in --tap-hints / --grasp are seconds after the first camera frame (approximate; each tap is refined
within +-0.15 s).  Writes into <session>/verify/:
  verification.json        all checks + tap table
  sync_summary.png         timeline (tactile, joint flexion, taps, grasp, camera timing, sync errors)
  taps.png                 per-tap close-up: video motion vs tactile impact, with the camera frame stamps
  synced_preview.webm      (VP9, plays in browsers) left RGB | tactile 24x31 | skeleton | joint angles, one video frame per camera frame
"""
import argparse
import json
import os

import cv2
import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

R, C = 24, 31
BONES = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (0, 9), (9, 10), (10, 11), (11, 12),
         (0, 13), (13, 14), (14, 15), (15, 16), (0, 17), (17, 18), (18, 19), (19, 20), (5, 9), (9, 13), (13, 17)]


def load_raw(path, stamp):
    rx, ts, msgs = [], [], []
    for line in open(path):
        r = json.loads(line)
        rx.append(r["host_rx_us"])
        ts.append(stamp(r["msg"]))
        msgs.append(r["msg"])
    return np.array(rx, np.int64), np.array(ts, np.int64), msgs


def stats(x):
    x = np.asarray(x, float)
    return dict(n=int(x.size), mean=float(x.mean()), p50=float(np.median(x)), p95=float(np.percentile(x, 95)),
                min=float(x.min()), max=float(x.max())) if x.size else dict(n=0)


def green_line_rows(img):
    """Rows corrupted by USB/YUYV transfer errors show up as saturated green lines."""
    b, g, r = img[:, :, 0].astype(int), img[:, :, 1].astype(int), img[:, :, 2].astype(int)
    greenish = (g > 120) & (g > r + 60) & (g > b + 60)
    return np.where(greenish.mean(1) > 0.25)[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("session")
    ap.add_argument("--tap-hints", default="")
    ap.add_argument("--grasp", default="")
    ap.add_argument("--glove-roi", default="", help="x0,y0,x1,y1 of the tap area in the left image (default: whole image)")
    ap.add_argument("--max-corrupted-fraction", type=float, default=0.01)
    ap.add_argument("--min-match-rate", type=float, default=0.99)
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--out", default="", help="output directory (default: <session>/verify)")
    a = ap.parse_args()
    D = a.session.rstrip("/")
    O = a.out or f"{D}/verify"
    os.makedirs(O, exist_ok=True)
    meta = json.load(open(f"{D}/meta.json"))
    summ = json.load(open(f"{D}/summary.json"))
    tol_us = meta["tolerance_ms"] * 1000
    rep = dict(session=D, checks={})

    # ------------------------------------------------------------ load
    cam = [json.loads(l) for l in open(f"{D}/raw/camera_frames.jsonl")]
    tc = np.array([c["t_camera_us"] for c in cam], np.int64)
    t0 = tc[0]
    sec = lambda t: (np.asarray(t) - t0) / 1e6  # noqa: E731
    _, tt, tmsg = load_raw(f"{D}/raw/tactile.jsonl", lambda m: m["header"]["timestamp_us"])
    _, tj, jmsg = load_raw(f"{D}/raw/hand_joint_angles.jsonl", lambda m: m["header"]["timestamp_us"])
    _, tsk, smsg = load_raw(f"{D}/raw/hand_skeleton.jsonl", lambda m: m["header"]["timestamp_us"])
    _, tf_t, _ = load_raw(f"{D}/raw/tf.jsonl", lambda m: m["transforms"][0]["timestamp_us"])
    X = np.array([m["data"] for m in tmsg], float)
    J = np.array([[f["angles"] for f in m["fingers"]] for m in jmsg], float)          # (n,5,5)
    Jc = np.array([[f["confidence"] for f in m["fingers"]] for m in jmsg], float)
    SK = np.array([[j["pose"]["position"] for j in m["joints"]] for m in smsg], float)   # (n,21,3)
    SQ = np.array([[[j["pose"]["orientation"][k] for k in "wxyz"] for j in m["joints"]] for m in smsg], float)
    names = [j["name"] for j in smsg[0]["joints"]]

    # ------------------------------------------------------------ camera
    d = np.diff(tc) / 1e3
    corrupt = {}
    for eye in ("left", "right"):
        bad = []
        for k, c in enumerate(cam):
            img = cv2.imread(f"{D}/{c['images'][eye]}")
            if img is None:
                bad.append((k, "unreadable"))
                continue
            rows = green_line_rows(img)
            if rows.size:
                bad.append((k, int(rows.size)))
        corrupt[eye] = bad
    both = sorted({k for k, _ in corrupt["left"]} | {k for k, _ in corrupt["right"]})
    rep["checks"]["camera"] = dict(
        frames=len(cam), images_left=len(os.listdir(f"{D}/frames/left")), images_right=len(os.listdir(f"{D}/frames/right")),
        timestamps_strictly_increasing=bool((d > 0).all()), frame_interval_ms=stats(d),
        fps_from_timestamps=float((len(tc) - 1) / ((tc[-1] - tc[0]) / 1e6)),
        dropped_frames_est=int(sum(round(x / np.median(d)) - 1 for x in d if x > 1.5 * np.median(d))),
        mono_to_realtime_offset_drift_us=int(max(c["mono_to_realtime_us"] for c in cam) - min(c["mono_to_realtime_us"] for c in cam)),
        green_line_corrupted_frames=dict(left=len(corrupt["left"]), right=len(corrupt["right"]), either=len(both),
                                         fraction=round(len(both) / len(cam), 4), frame_indices=both))

    # ------------------------------------------------------------ glove streams
    valid = (X >= 0).all(0)
    tot = X[:, valid].sum(1)
    seq = np.array([m["header"]["seq"] for m in tmsg])
    rep["checks"]["tactile"] = dict(
        frames=len(X), rate_hz=float((len(tt) - 1) / ((tt[-1] - tt[0]) / 1e6)), cells_per_frame=int(X.shape[1]),
        valid_cells=int(valid.sum()), value_range=[float(X[:, valid].min()), float(X[:, valid].max())],
        nan=int(np.isnan(X).sum()), seq_gaps=int((np.diff(seq) - 1).clip(0).sum()),
        timestamps_strictly_increasing=bool((np.diff(tt) > 0).all()), interval_ms=stats(np.diff(tt) / 1e3))
    rep["checks"]["hand_joint_angles"] = dict(
        frames=len(J), shape_per_frame=list(J.shape[1:]), rate_hz=float((len(tj) - 1) / ((tj[-1] - tj[0]) / 1e6)),
        nan=int(np.isnan(J).sum()), range_rad=[float(J.min()), float(J.max())],
        confidence=stats(Jc.ravel()), timestamps_strictly_increasing=bool((np.diff(tj) > 0).all()),
        interval_ms=stats(np.diff(tj) / 1e3), frame_id=jmsg[0]["header"]["frame_id"])
    qn = np.linalg.norm(SQ, axis=2)
    bone = np.linalg.norm(SK[:, [b for _, b in BONES[:20]]] - SK[:, [a for a, _ in BONES[:20]]], axis=2)
    rep["checks"]["hand_skeleton"] = dict(
        frames=len(SK), joints=len(names), joint_names=names, rate_hz=float((len(tsk) - 1) / ((tsk[-1] - tsk[0]) / 1e6)),
        nan=int(np.isnan(SK).sum()), quaternion_norm_error_max=float(abs(qn - 1).max()),
        bone_length_variation_max_mm=float((bone.max(0) - bone.min(0)).max() * 1000),
        timestamps_strictly_increasing=bool((np.diff(tsk) > 0).all()), frame_id=smsg[0]["header"]["frame_id"],
        calibration_profile=meta["profile"])
    rep["checks"]["tf"] = dict(frames=len(tf_t), rate_hz=float((len(tf_t) - 1) / ((tf_t[-1] - tf_t[0]) / 1e6)))

    # ------------------------------------------------------------ independent re-check of the synchronization
    def nearest(ts, t):
        i = np.clip(np.searchsorted(ts, t), 1, len(ts) - 1)
        return np.where(np.abs(ts[i - 1] - t) <= np.abs(ts[i] - t), i - 1, i)

    synced = [json.loads(l) for l in open(f"{D}/synced.jsonl")]
    sync_chk = {}
    streams = [("tactile", tt), ("hand_joint_angles", tj), ("hand_skeleton", tsk), ("tf", tf_t)]
    if os.path.exists(f"{D}/raw/imu_raw_palm.jsonl"):
        _, ti, _ = load_raw(f"{D}/raw/imu_raw_palm.jsonl", lambda m: m["header"]["timestamp_us"])
        streams.append(("imu_raw/palm", ti))
        rep["checks"]["imu_raw/palm"] = dict(frames=len(ti), rate_hz=float((len(ti) - 1) / ((ti[-1] - ti[0]) / 1e6)))
    for name, ts in streams:
        ts_sorted = np.sort(ts)
        tcam = np.array([s["t_camera_us"] for s in synced], np.int64)
        best = ts_sorted[nearest(ts_sorted, tcam)]
        got = np.array([s["topics"][name].get("t_common_us", -1) for s in synced], np.int64)
        ok = np.array([s["topics"][name]["status"] == "ok" for s in synced])
        err = (got - tcam)[ok] / 1e3
        sync_chk[name] = dict(matched=int(ok.sum()), missing=int((~ok).sum()),
                              match_rate=float(ok.mean()), same_as_offline_nearest=int((got[ok] == best[ok]).sum()),
                              offline_would_match=int((np.abs(best - tcam) <= tol_us).sum()),
                              abs_error_ms=stats(np.abs(err)), signed_error_ms=stats(err))
    rep["checks"]["synchronization"] = dict(rows=len(synced), tolerance_ms=meta["tolerance_ms"], topics=sync_chk,
                                            recorder_summary_match_rate={k: v["match_rate"] for k, v in summ["topics"].items()})

    # ------------------------------------------------------------ taps: tactile impact vs video landing
    Xv = X[:, valid]
    rise = np.clip(np.diff(Xv, axis=0, prepend=Xv[:1]), 0, None).sum(1)
    if a.glove_roi:
        x0, y0, x1, y1 = map(int, a.glove_roi.split(","))
    else:
        h0, w0 = cv2.imread(f"{D}/{cam[0]['images']['left']}").shape[:2]
        x0, y0, x1, y1 = 0, 0, w0, h0
    taps = []
    hints = [float(h) for h in a.tap_hints.split(",") if h]
    for n, h in enumerate(hints, 1):
        w = np.where((tt >= t0 + (h - 0.15) * 1e6) & (tt <= t0 + (h + 0.15) * 1e6))[0]
        ip = w[np.argmax(rise[w])]
        base = np.median(rise[w])
        j = ip
        while j > w[0] and rise[j - 1] > base + 0.3 * (rise[ip] - base):
            j -= 1
        ks = [k for k in range(len(cam)) if h - 0.35 <= sec(tc[k]) <= h + 0.25]
        g = [cv2.cvtColor(cv2.imread(f"{D}/{cam[k]['images']['left']}")[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(float)
             for k in ks]
        if not a.glove_roi:
            # auto ROI: the 2x2-cell window (of an 8x8 grid) with the most motion around this tap = the tapping hand,
            # so unrelated motion elsewhere in the scene does not shift the landing frame
            hh, ww = g[0].shape
            cy, cx = hh // 8, ww // 8
            tot_m = sum(np.abs(g[i + 1] - g[i]) for i in range(len(g) - 1))
            best = max(((r, c) for r in range(7) for c in range(7)),
                       key=lambda rc: tot_m[rc[0] * cy:(rc[0] + 2) * cy, rc[1] * cx:(rc[1] + 2) * cx].sum())
            g = [x[best[0] * cy:(best[0] + 2) * cy, best[1] * cx:(best[1] + 2) * cx] for x in g]
            roi_used = [x0 + best[1] * cx, y0 + best[0] * cy, x0 + (best[1] + 2) * cx, y0 + (best[0] + 2) * cy]
        else:
            roi_used = [x0, y0, x1, y1]
        m = np.array([np.abs(g[i + 1] - g[i]).mean() for i in range(len(g) - 1)])     # motion into frame ks[i+1]
        # landing frame = first frame after the motion peak whose following frame is static again
        pk = int(np.argmax(m))
        land = pk + 1                                                       # index into ks
        while land < len(m) and m[land] > 0.35 * m[pk]:
            land += 1
        k_land, k_prev = ks[land], ks[land - 1]
        t_vis = (tc[k_land] + tc[k_prev]) / 2                               # contact between these two frames
        taps.append(dict(tap=n, hint_s=h, tactile_peak_s=float(sec(tt[ip])), tactile_onset_s=float(sec(tt[j])),
                         video_last_moving_frame=int(k_prev), video_landing_frame=int(k_land),
                         video_contact_s=float(sec(t_vis)), video_contact_uncertainty_ms=float((tc[k_land] - tc[k_prev]) / 2e3),
                         tactile_peak_minus_video_ms=float((tt[ip] - t_vis) / 1e3),
                         tactile_onset_minus_video_ms=float((tt[j] - t_vis) / 1e3), video_roi_xyxy=roi_used,
                         motion_series=[[float(sec(tc[ks[i + 1]])), float(m[i])] for i in range(len(m))]))
    if taps:
        pk = np.array([t["tactile_peak_minus_video_ms"] for t in taps])
        on = np.array([t["tactile_onset_minus_video_ms"] for t in taps])
        rep["taps"] = dict(
            method="tactile: max summed positive change over valid cells (onset = 30% rise); video: motion energy in the "
                   "glove ROI, contact = midpoint between last moving frame and landing frame (V4L2 stamps)",
            taps=[{k: v for k, v in t.items() if k != "motion_series"} for t in taps],
            tactile_peak_minus_video_ms=dict(mean=float(pk.mean()), std=float(pk.std(ddof=1)) if len(pk) > 1 else None),
            tactile_onset_minus_video_ms=dict(mean=float(on.mean()), std=float(on.std(ddof=1)) if len(on) > 1 else None),
            start_vs_end_difference_ms=float(pk[2:].mean() - pk[:2].mean()) if len(pk) == 4 else None)

    grasp = [float(x) for x in a.grasp.split(",") if x]
    if grasp:
        gm = (sec(tt) >= grasp[0]) & (sec(tt) <= grasp[1])
        jm = (sec(tj) >= grasp[0]) & (sec(tj) <= grasp[1])
        pre = (sec(tt) >= grasp[0] - 4) & (sec(tt) < grasp[0] - 1.5)
        jpre = (sec(tj) >= grasp[0] - 4) & (sec(tj) < grasp[0] - 1.5)
        rep["grasp"] = dict(window_s=grasp, tactile_total_pre_mean=float(tot[pre].mean()), tactile_total_grasp_mean=float(tot[gm].mean()),
                            tactile_total_grasp_max=float(tot[gm].max()),
                            joint_flexion_pre_mean_rad=float(J[jpre][:, :, :4].mean()), joint_flexion_grasp_mean_rad=float(J[jm][:, :, :4].mean()))
    # ------------------------------------------------------------ verdict
    fails, warns = [], []
    cc = rep["checks"]["camera"]
    if cc["green_line_corrupted_frames"]["fraction"] > a.max_corrupted_fraction:
        fails.append(f"corrupted RGB frames {cc['green_line_corrupted_frames']['either']}/{cc['frames']}")
    elif cc["green_line_corrupted_frames"]["either"]:
        warns.append(f"{cc['green_line_corrupted_frames']['either']} corrupted RGB frame(s) (flagged)")
    if cc["dropped_frames_est"]:
        warns.append(f"{cc['dropped_frames_est']} camera frame(s) dropped")
    if not (cc["images_left"] == cc["images_right"] == cc["frames"] == len(synced)):
        fails.append("image / frame count mismatch")
    for n, v in sync_chk.items():
        if v["match_rate"] < a.min_match_rate:
            fails.append(f"{n} match rate {v['match_rate']:.3f}")
        n_diff = v["matched"] - v["same_as_offline_nearest"]
        if n_diff:
            # the online synchronizer stops waiting after max_wait_ms; a closer sample that arrives later is missed.
            # Harmless while every pick is within tolerance; fail only if it is frequent.
            msg = f"{n}: {n_diff} frame(s) where a closer sample arrived after the wait budget (all within tolerance)"
            (fails if n_diff > 0.01 * v["matched"] else warns).append(msg)
    tc_ = rep["checks"]["tactile"]
    if abs(tc_["rate_hz"] - 120) > 1 or tc_["cells_per_frame"] != 744:
        fails.append(f"tactile {tc_['rate_hz']:.1f} Hz / {tc_['cells_per_frame']} cells")
    for n in ("hand_joint_angles", "hand_skeleton"):
        if rep["checks"][n]["nan"]:
            fails.append(f"{n} has NaN")
    if len(taps) != 4:
        warns.append(f"{len(taps)} tap(s) given/detected instead of 4")
    rep["verdict"] = dict(passed=not fails, failures=fails, warnings=warns)
    json.dump(rep, open(f"{O}/verification.json", "w"), indent=2)

    # ------------------------------------------------------------ summary figure
    flex = J[:, :, :4].mean(2)                                               # per-finger mean flexion
    fig, ax = plt.subplots(5, 1, figsize=(15, 13), sharex=False, gridspec_kw=dict(height_ratios=[1.2, 1, 1.1, 0.8, 0.9]))
    for axx in ax[:3]:
        for t in taps:
            axx.axvline(t["video_contact_s"], color="#d62728", lw=0.8, alpha=0.6)
        if grasp:
            axx.axvspan(*grasp, color="#2ca02c", alpha=0.08)
    ax[0].plot(sec(tt), tot, lw=0.7, color="#333")
    ax[0].set_ylabel("tactile total\n(sum of valid cells)")
    a2 = ax[0].twinx()
    a2.plot(sec(tt), rise, lw=0.5, color="#1f77b4", alpha=0.7)
    a2.set_ylabel("impact (sum of rises)", color="#1f77b4")
    ax[0].set_title(f"{os.path.basename(D)} — red: taps (video contact), green: grasp window")
    fn = ["thumb", "index", "middle", "ring", "little"]
    for i in range(5):
        ax[1].plot(sec(tj), flex[:, i], lw=0.8, label=fn[i])
    ax[1].set_ylabel("joint angles\nmean of 4 joints (rad)")
    ax[1].legend(ncol=5, fontsize=8, loc="upper left")
    tipd = np.linalg.norm(SK[:, 4] - SK[:, 8], axis=1) * 1000
    ax[2].plot(sec(tsk), tipd, lw=0.8, color="#9467bd")
    ax[2].set_ylabel("skeleton\nthumb–index tip (mm)")
    ax[2].set_xlabel("time since first camera frame (s)")
    ax[3].plot(sec(tc[1:]), d, ".", ms=2, color="#555")
    ax[3].set_ylabel("camera frame\ninterval (ms)")
    if both:
        ax[3].plot(sec(tc[both]), np.full(len(both), np.median(d)), "|", color="#2ca02c", ms=12, label="green-line corrupted frame")
        ax[3].legend(fontsize=8, loc="upper right")
    for name, col in [("tactile", "#333"), ("hand_joint_angles", "#ff7f0e"), ("tf", "#1f77b4")]:
        e = [s["topics"][name]["sync_error_ms"] for s in synced if s["topics"][name]["status"] == "ok"]
        ax[4].hist(e, bins=np.arange(-10, 10.5, 0.5), histtype="step", lw=1.2, color=col,
                   label=f"{name}: |err| p95 {np.percentile(np.abs(e), 95):.2f} ms, matched {len(e)}/{len(synced)}")
    ax[4].set_xlabel("t_sensor − t_camera of the matched sample (ms)   [tolerance ±%g ms]" % meta["tolerance_ms"])
    ax[4].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(f"{O}/sync_summary.png", dpi=110)
    plt.close(fig)

    if taps:
        fig, axs = plt.subplots(1, len(taps), figsize=(4.2 * len(taps), 3.6))
        for axx, t in zip(np.atleast_1d(axs), taps):
            ms = np.array(t["motion_series"])
            axx.plot((ms[:, 0] - t["video_contact_s"]) * 1e3, ms[:, 1] / ms[:, 1].max(), "o-", ms=3, label="video motion (ROI)")
            w = (sec(tt) > t["video_contact_s"] - 0.35) & (sec(tt) < t["video_contact_s"] + 0.25)
            axx.plot((sec(tt[w]) - t["video_contact_s"]) * 1e3, rise[w] / rise[w].max(), lw=1, label="tactile impact")
            axx.axvline(0, color="#d62728", lw=0.8)
            axx.axvline(t["tactile_peak_minus_video_ms"], color="#1f77b4", ls="--", lw=0.8)
            axx.set_title(f"tap {t['tap']}: tactile peak {t['tactile_peak_minus_video_ms']:+.0f} ms", fontsize=10)
            axx.set_xlabel("ms from video contact")
        np.atleast_1d(axs)[0].legend(fontsize=7)
        fig.tight_layout()
        fig.savefig(f"{O}/taps.png", dpi=110)
        plt.close(fig)

    if a.no_video:
        print(json.dumps(rep, indent=1)[:4000])
        return

    # ------------------------------------------------------------ synchronized preview video
    vmax = float(np.percentile(X[:, valid], 99.5))
    W, H = 1600, 900
    import av
    vout = av.open(f"{O}/synced_preview.webm", "w", format="webm")
    vst = vout.add_stream("libvpx-vp9", rate=30)
    vst.width, vst.height, vst.pix_fmt = W, H, "yuv420p"
    vst.options = {"crf": "34", "b": "0", "deadline": "realtime", "cpu-used": "8", "row-mt": "1", "threads": "8"}
    n_out = 0
    tap_frames = {t["video_landing_frame"]: t["tap"] for t in taps}
    for s in synced:
        k = s["frame_idx"]
        canvas = np.full((H, W, 3), 24, np.uint8)
        L = cv2.resize(cv2.imread(f"{D}/{s['image']['left']}"), (960, 540))
        Rr = cv2.resize(cv2.imread(f"{D}/{s['image']['right']}"), (320, 180))
        canvas[0:540, 0:960] = L
        canvas[540:720, 0:320] = Rr
        ts = s["topics"]
        # tactile grid
        tp = ts["tactile"]
        if tp["status"] == "ok":
            g = np.array(tp["data"]["data"], float).reshape(R, C)
            img = cv2.applyColorMap(np.clip(g / vmax * 255, 0, 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
            img[g < 0] = (60, 60, 60)
            canvas[20:20 + R * 16, 980:980 + C * 16] = cv2.resize(img, (C * 16, R * 16), interpolation=cv2.INTER_NEAREST)
        # skeleton (wrist frame): two orthographic views
        sk = ts["hand_skeleton"]
        if sk["status"] == "ok":
            P = np.array([j["pose"]["position"] for j in sk["data"]["joints"]])
            for (ox, oy, ax1, ax2, lab) in [(1080, 600, 0, 2, "x-z"), (1380, 600, 1, 2, "y-z")]:
                pts = [(int(ox + p[ax1] * 1300), int(oy - p[ax2] * 1300 - 120)) for p in P]
                for i, j in BONES:
                    cv2.line(canvas, pts[i], pts[j], (200, 200, 200), 2, cv2.LINE_AA)
                for i, p in enumerate(pts):
                    cv2.circle(canvas, p, 4, (0, 200, 255) if i in (4, 8, 12, 16, 20) else (255, 160, 0), -1)
                cv2.putText(canvas, f"skeleton {lab}", (ox - 100, 440), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)
        # joint angle bars
        ja = ts["hand_joint_angles"]
        if ja["status"] == "ok":
            A = np.array([f["angles"] for f in ja["data"]["fingers"]])
            for fi in range(5):
                for ji in range(5):
                    v = A[fi, ji]
                    x = 360 + fi * 120 + ji * 20
                    cv2.rectangle(canvas, (x, 860), (x + 14, int(860 - np.clip(v, -0.5, 1.8) * 70)), (90, 200, 90), -1)
                cv2.putText(canvas, fn[fi], (360 + fi * 120, 885), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (220, 220, 220), 1)
        tsec = (s["t_camera_us"] - t0) / 1e6
        lines = [f"frame {k}   t = {tsec:7.3f} s", "sync error (ms):"] + [
            f"  {n:18s} {v['sync_error_ms']:+6.2f}" if v["status"] == "ok" else f"  {n:18s} MISSING" for n, v in ts.items()]
        if k in both:
            lines.append("  ! green-line corrupted frame")
        for i, txt in enumerate(lines):
            cv2.putText(canvas, txt, (10, 750 + i * 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (230, 230, 230), 1, cv2.LINE_AA)
        if grasp and grasp[0] <= tsec <= grasp[1]:
            cv2.putText(canvas, "GRASP", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (80, 255, 80), 3)
        for t in taps:
            if abs(tsec - t["video_contact_s"]) < 0.1:
                cv2.putText(canvas, f"TAP {t['tap']}", (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (80, 80, 255), 3)
        cv2.putText(canvas, "left RGB (ZED Mini)", (10, 530), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
        cv2.putText(canvas, "tactile 24x31", (980, 418), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)
        cv2.putText(canvas, "joint angles (rad)", (360, 640), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)
        vf = av.VideoFrame.from_ndarray(canvas, format="bgr24").reformat(format="yuv420p")
        vf.pts = n_out
        n_out += 1
        for pkt in vst.encode(vf):
            vout.mux(pkt)
    for pkt in vst.encode():
        vout.mux(pkt)
    vout.close()
    print(json.dumps({k: v for k, v in rep.items() if k != "checks"}, indent=1))


if __name__ == "__main__":
    main()
