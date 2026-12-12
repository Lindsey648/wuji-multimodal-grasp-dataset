"""Online double-tap detector for the Wuji right glove (palm IMU + tactile).

A *tap* = a sharp impact spike in the palm accelerometer (high-pass |a|, imu_raw/palm, ~800 Hz)
          that coincides with a rise in summed tactile pressure (within -60..+100 ms).
A *double tap* = two taps 0.15-1.0 s apart that are *isolated*: no other tap in the 1.0 s before the
          first one and none in the 0.6 s after the second one.  Grasping/manipulation produces either no sharp
          IMU impacts, or bursts of several contacts, so it does not form an isolated pair.
State machine:  WAIT_OPEN --double tap--> ACTION --(>= min_action_s) double tap--> TAIL --tail_s--> stop

All times are common-clock µs (same clock as record_sync).  Every candidate impact / tap / decision is
logged through `log(dict)` so thresholds can be audited and re-tuned after a trial.
"""
import math
import threading
from collections import deque


class TapDetector:
    def __init__(self, log=print, imu_k=8.0, imu_abs=4.0, tact_k=4.0, tact_abs=0.5, pair_min_s=0.15,
                 pair_max_s=1.0, iso_before_s=1.0, iso_after_s=0.6, min_action_s=2.0, tail_s=5.0, ignore_first_s=0.5,
                 close_rel=0.35, pair_ratio=3.0, tact_cap=1.0):
        self.log = log
        self.imu_k, self.imu_abs, self.tact_k, self.tact_abs = imu_k, imu_abs, tact_k, tact_abs
        self.pair_min, self.pair_max = int(pair_min_s * 1e6), int(pair_max_s * 1e6)
        self.iso_before, self.iso_after = int(iso_before_s * 1e6), int(iso_after_s * 1e6)
        self.min_action, self.tail = int(min_action_s * 1e6), int(tail_s * 1e6)
        self.ignore_first = int(ignore_first_s * 1e6)
        self.close_rel, self.pair_ratio = close_rel, pair_ratio
        self.tact_cap = tact_cap            # the adaptive tactile threshold never exceeds this (taps rise 1.8-3.8)
        self.open_strength = None
        self.lock = threading.Lock()
        # IMU high-pass state
        self.ema = None
        self.t_prev_imu = None
        self.noise = None                      # slow EMA of |hp|
        self.peak = None                       # (t, value) of the impact being tracked
        self.below_since = None
        # tactile
        self.prev_tact = None
        self.tact = deque()                    # (t, rise)
        self.tact_noise = None
        # events
        self.pending = deque()                 # IMU impacts waiting for tactile confirmation
        self.taps = []                         # confirmed taps: (t, imu_peak, tact_peak)
        self.state = "WAIT_OPEN"
        self.t_start = None
        self.open_pair = self.close_pair = None
        self.stop_at_us = None

    # ------------------------------------------------------------ inputs
    def add_tactile(self, t, data):
        with self.lock:
            if self.t_start is None:
                self.t_start = t
            if self.prev_tact is not None and len(self.prev_tact) == len(data):
                rise = sum(b - a for a, b in zip(self.prev_tact, data) if a >= 0 and b > a)
                self.tact.append((t, rise))
                a = 0.002
                self.tact_noise = rise if self.tact_noise is None else (1 - a) * self.tact_noise + a * min(rise, 3 * (self.tact_noise or rise) + 1e-6)
                while self.tact and t - self.tact[0][0] > 3_000_000:
                    self.tact.popleft()
            self.prev_tact = data
            self._confirm(t)

    def add_imu(self, t, ax, ay, az):
        with self.lock:
            if self.t_start is None:
                self.t_start = t
            if self.ema is None:
                self.ema, self.t_prev_imu = [ax, ay, az], t
                return
            dt = max(1, t - self.t_prev_imu) / 1e6
            self.t_prev_imu = t
            al = 1 - math.exp(-dt / 0.03)                   # 30 ms high-pass
            hp = [v - e for v, e in zip((ax, ay, az), self.ema)]
            self.ema = [e + al * (v - e) for v, e in zip((ax, ay, az), self.ema)]
            m = math.sqrt(sum(x * x for x in hp))
            # noise floor: slow EMA, outliers clipped so impacts do not inflate it
            self.noise = m if self.noise is None else self.noise + 0.0005 * (min(m, 3 * self.noise + 0.05) - self.noise)
            thr = max(self.imu_abs, self.imu_k * self.noise)
            if m > thr:
                if self.peak is None or m > self.peak[1]:
                    self.peak = (t, m, thr)
                self.below_since = None
            elif self.peak is not None:
                self.below_since = self.below_since or t
                if t - self.below_since > 20_000:               # impact finished
                    tp, mp, th = self.peak
                    self.peak = None
                    if not self.pending or tp - self.pending[-1][0] > 120_000:   # refractory
                        self.pending.append((tp, mp, th))
                        self.log(dict(event="imu_impact", t_us=tp, imu_hp=round(mp, 2), imu_thr=round(th, 2)))
            self._confirm(t)

    # ------------------------------------------------------------ logic
    def _confirm(self, now):
        if not self.tact:
            return
        t_tact_last = self.tact[-1][0]
        while self.pending and t_tact_last >= self.pending[0][0] + 100_000:
            tp, mp, _ = self.pending.popleft()
            win = [r for (t, r) in self.tact if tp - 60_000 <= t <= tp + 100_000]
            tr = max(win) if win else 0.0
            tthr = max(self.tact_abs, min(self.tact_cap, self.tact_k * (self.tact_noise or 0)))
            ok = tr >= tthr and tp - self.t_start >= self.ignore_first
            self.log(dict(event="tap" if ok else "impact_rejected", t_us=tp, imu_hp=round(mp, 2),
                          tactile_rise=round(tr, 3), tactile_thr=round(tthr, 3)))
            if ok:
                self.taps.append((tp, mp, tr))
        self._pairs(now)

    def _pairs(self, now):
        if self.state == "TAIL":
            return
        # a pair (i-1, i) is final once iso_after has elapsed after its second tap.
        # After the opening pair, only taps at least close_rel x as strong (IMU) as the opening taps count,
        # so soft manipulation contacts can neither form a closing pair nor break its isolation.
        taps = self.taps
        if self.open_strength is not None:
            taps = [x for x in taps if x[1] >= self.close_rel * self.open_strength]
        T = [x[0] for x in taps]
        S = [x[1] for x in taps]
        for i in range(1, len(T)):
            t1, t2 = T[i - 1], T[i]
            if now < t2 + self.iso_after or not (self.pair_min <= t2 - t1 <= self.pair_max):
                continue
            if max(S[i - 1], S[i]) > self.pair_ratio * min(S[i - 1], S[i]):
                continue
            if i >= 2 and t1 - T[i - 2] < self.iso_before:
                continue
            if i + 1 < len(T) and T[i + 1] - t2 < self.iso_after:
                continue
            if self.state == "WAIT_OPEN" and self.open_pair is None:
                self.open_pair = (t1, t2)
                self.open_strength = min(S[i - 1], S[i])
                self.state = "ACTION"
                self.log(dict(event="OPEN_DOUBLE_TAP", t1_us=t1, t2_us=t2, imu_strength=round(self.open_strength, 2)))
                return
            elif self.state == "ACTION" and t1 > self.open_pair[1] and t1 - self.open_pair[1] >= self.min_action:
                self.close_pair = (t1, t2)
                self.state = "TAIL"
                self.stop_at_us = t2 + self.tail
                self.log(dict(event="CLOSE_DOUBLE_TAP", t1_us=t1, t2_us=t2, stop_at_us=self.stop_at_us))
                return

    def summary(self):
        return dict(state=self.state, open_pair_us=self.open_pair, close_pair_us=self.close_pair,
                    open_strength=self.open_strength,
                    taps_us=[t for t, _, _ in self.taps], imu_noise=self.noise, tactile_noise=self.tact_noise,
                    params=dict(imu_k=self.imu_k, imu_abs=self.imu_abs, tact_k=self.tact_k, tact_abs=self.tact_abs,
                                pair_s=[self.pair_min / 1e6, self.pair_max / 1e6], iso_before_s=self.iso_before / 1e6,
                                iso_after_s=self.iso_after / 1e6, min_action_s=self.min_action / 1e6, tail_s=self.tail / 1e6,
                                close_rel=self.close_rel, pair_ratio=self.pair_ratio, tact_cap=self.tact_cap))


# ---------------------------------------------------------------- self-test with synthetic streams
def _selftest():
    import random
    random.seed(1)
    ev = []
    det = TapDetector(log=ev.append)
    taps = [3.0, 3.45, 12.0, 12.4]                       # open pair, close pair (s)
    grasp = [6.0, 6.3, 6.5, 7.1, 7.4, 8.8, 9.0]          # manipulation contacts: soft impacts / bursts
    t = 0.0
    tact = [0.1] * 534
    k = 0
    while t < 20:
        t_us = int(t * 1e6)
        a = [random.gauss(0, 0.15) for _ in range(3)]
        for tp in taps:
            if 0 <= t - tp < 0.01:
                a[2] += 25 * math.exp(-(t - tp) / 0.003)
        for g in grasp:
            if 0 <= t - g < 0.02:
                a[0] += 6 * math.exp(-(t - g) / 0.006)
        det.add_imu(t_us, 0.3 + a[0], a[1], 9.8 + a[2])
        if k % 7 == 0:                                   # ~114 Hz tactile
            bump = any(0 <= t - tp < 0.05 for tp in taps + grasp)
            tact = [max(0.0, v + random.gauss(0, 0.002) + (0.05 if bump else -0.01 * (v - 0.1))) for v in tact]
            det.add_tactile(t_us, tact)
        k += 1
        t += 1 / 800
    s = det.summary()
    assert s["open_pair_us"] and abs(s["open_pair_us"][0] / 1e6 - 3.0) < 0.05, s
    assert s["close_pair_us"] and abs(s["close_pair_us"][0] / 1e6 - 12.0) < 0.05, s
    assert abs(det.stop_at_us / 1e6 - 17.4) < 0.05
    print("selftest ok:", {k: v for k, v in s.items() if k != "params"})
    return ev


def replay(session, **kw):
    """Run the detector offline on a recorded session's raw streams (same clock mapping as the recorder)."""
    import heapq
    import json
    meta = json.load(open(f"{session}/meta.json"))
    off = {t: (meta["clock_check_warmup"].get(t) or {}).get("offset_us", 0) for t in ("tactile", "imu_raw/palm")}

    def stream(path, topic):
        for line in open(path):
            m = json.loads(line)["msg"]
            yield m["header"]["timestamp_us"] + off[topic], topic, m
    ev = []
    det = TapDetector(log=ev.append, **kw)
    for t, topic, m in heapq.merge(stream(f"{session}/raw/tactile.jsonl", "tactile"),
                                   stream(f"{session}/raw/imu_raw_palm.jsonl", "imu_raw/palm"), key=lambda x: x[0]):
        if topic == "tactile":
            det.add_tactile(t, m["data"])
        else:
            a = m["linear_acceleration"]
            det.add_imu(t, a["x"], a["y"], a["z"])
    return det.summary(), ev


if __name__ == "__main__":
    # python capture/tap_detector.py                      -> synthetic self-test
    # python capture/tap_detector.py <session> [--out F]  -> offline re-detection on a recorded session
    import argparse
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument("session", nargs="?")
    ap.add_argument("--out", default="", help="default: <session>/tap_events_offline.json")
    a = ap.parse_args()
    if a.session:
        s, ev = replay(a.session)
        json.dump(dict(summary=s, events=ev), open(a.out or f"{a.session}/tap_events_offline.json", "w"), indent=1)
        print(json.dumps({k: v for k, v in s.items() if k != "params"}))
    else:
        _selftest()
