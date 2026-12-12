#!/usr/bin/env python3
"""Summarize all accepted sequences of a dataset as a Markdown table (results / data quality).

    python processing/summarize_dataset.py $WUJI_DATASET > docs/results.md
"""
import json
import sys

import numpy as np


def main():
    root = sys.argv[1]
    seqs = json.load(open(f"{root}/image/anno/seq_status.json"))
    rows, agg = [], {}
    for st in sorted(seqs, key=lambda s: s.split("/")[1]):
        E = f"{root}/extensions/wuji/{st.replace('/', '__')}"
        info = json.load(open(f"{E}/sequence_info.json"))
        v = json.load(open(f"{E}/verify/verification.json"))
        c = v["checks"]
        z = np.load(f"{E}/wuji_synced.npz")
        sy = c["synchronization"]["topics"]
        taps = v.get("taps", {}).get("tactile_peak_minus_video_ms", {})
        stop = info.get("stop_reason")
        rows.append(dict(
            trial=info["trial"], seq=st, frames=info["n_frames"], dur=(int(z["t_camera_us"][-1]) - int(z["t_camera_us"][0])) / 1e6,
            fps=c["camera"]["fps_from_timestamps"], drop=c["camera"]["dropped_frames_est"],
            corrupt=c["camera"]["green_line_corrupted_frames"]["either"], tact_hz=c["tactile"]["rate_hz"],
            tact_gaps=c["tactile"]["seq_gaps"], stop=stop, action=int((z["phase"] == "action").sum()),
            match=min(t["match_rate"] for t in sy.values()),
            p95={k: t["abs_error_ms"]["p95"] for k, t in sy.items()}, mx={k: t["abs_error_ms"]["max"] for k, t in sy.items()},
            tap=taps, verdict="pass" if v["verdict"]["passed"] else "FAIL", warn=len(v["verdict"]["warnings"])))
        for k, t in sy.items():
            agg.setdefault(k, []).append(t["abs_error_ms"]["mean"])
    print("| Trial | Sequence | Frames | Duration (s) | Camera fps | Dropped / corrupted frames | Tactile Hz (gaps) "
          "| Action frames | Stop | Min match rate | Tap offset tactile−video (ms) | Verdict |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        tap = f"{r['tap']['mean']:+.0f} ± {r['tap']['std']:.0f}" if r["tap"] else "–"
        print(f"| `{r['trial']}` | `{r['seq']}` | {r['frames']} | {r['dur']:.1f} | {r['fps']:.2f} | {r['drop']} / {r['corrupt']} "
              f"| {r['tact_hz']:.2f} ({r['tact_gaps']}) | {r['action']} | {r['stop']} | {r['match'] * 100:.1f}% | {tap} | {r['verdict']} |")
    print()
    topics = list(rows[0]["p95"])
    print("| Sync error \\|t_sensor − t_camera\\| (ms) | " + " | ".join(f"`{t}`" for t in topics) + " |")
    print("|---|" + "---|" * len(topics))
    for r in rows:
        print(f"| `{r['trial']}` p95 / max | " + " | ".join(f"{r['p95'][t]:.2f} / {r['mx'][t]:.2f}" for t in topics) + " |")
    print("| mean over trials (mean error) | " + " | ".join(f"{np.mean(agg[t]):.2f}" for t in topics) + " |")


if __name__ == "__main__":
    main()
