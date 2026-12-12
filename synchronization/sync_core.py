"""Queue-based multi-topic synchronization, modelled on ROS 2 message_filters.

- TopicCache          ~ message_filters.Cache: a bounded, time-ordered queue of (t_common_us, msg) per topic.
- CameraRefSynchronizer: like ApproximateTimeSynchronizer, but with a fixed reference topic (the RGB camera):
      for each camera frame, wait briefly for the sensor samples around it, then for every other topic pick
          sample = argmin |t_sensor - t_camera|
      and accept it only if |t_sensor - t_camera| <= tolerance (else the topic is marked missing for that frame).

No ROS dependency; plain threads + locks.  All times are integer microseconds on one common clock
(host CLOCK_REALTIME, i.e. Unix epoch µs), see record_sync.py for how each source is mapped onto it.
"""
import bisect
import threading
import time
from collections import deque


def now_us():
    return time.time_ns() // 1000


class TopicCache:
    """Time-ordered cache of the most recent messages of one topic (message_filters.Cache)."""

    def __init__(self, name, keep_s=3.0):
        self.name = name
        self.keep_us = int(keep_s * 1e6)
        self._t = deque()
        self._m = deque()
        self._lock = threading.Lock()
        self.n_in = 0
        self.n_out_of_order = 0
        self.last_t = None

    def add(self, t_us, msg):
        with self._lock:
            self.n_in += 1
            if self._t and t_us < self._t[-1]:
                # out-of-order stamp: keep the queue sorted (rare; counted for the report)
                self.n_out_of_order += 1
                i = bisect.bisect_right(list(self._t), t_us)
                self._t.insert(i, t_us)
                self._m.insert(i, msg)
            else:
                self._t.append(t_us)
                self._m.append(msg)
            self.last_t = self._t[-1]
            while self._t and self._t[-1] - self._t[0] > self.keep_us:
                self._t.popleft()
                self._m.popleft()

    def newest_time(self):
        with self._lock:
            return self._t[-1] if self._t else None

    def closest(self, t_us):
        """Return (t, msg) minimizing |t - t_us|, or None if empty."""
        with self._lock:
            if not self._t:
                return None
            ts = list(self._t)
            i = bisect.bisect_left(ts, t_us)
            best = None
            for j in (i - 1, i):
                if 0 <= j < len(ts) and (best is None or abs(ts[j] - t_us) < abs(ts[best] - t_us)):
                    best = j
            return ts[best], self._m[best]


class CameraRefSynchronizer:
    """Match every camera frame to the nearest sample of each sensor topic."""

    def __init__(self, caches, tolerance_ms=10.0, max_wait_ms=40.0, on_sample=None):
        self.caches = caches                      # dict name -> TopicCache (sensor topics only)
        self.tol_us = int(tolerance_ms * 1000)
        self.max_wait_us = int(max_wait_ms * 1000)
        self.on_sample = on_sample                # callback(sample_dict)
        self._frames = deque()                    # pending (t_cam_us, frame_info)
        self._cv = threading.Condition()
        self._stop = False
        self.stats = {n: dict(matched=0, missing=0, abs_err_us=[]) for n in caches}
        self.n_frames = 0
        self.wait_us = []
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def push_frame(self, t_cam_us, frame_info):
        with self._cv:
            self._frames.append((t_cam_us, frame_info))
            self._cv.notify()

    def stop(self):
        """Process the frames still queued (with the normal waiting rule), then stop."""
        with self._cv:
            self._stop = True
            self._cv.notify()
        self._thread.join()

    def _ready(self, t_cam):
        # ready when every topic already has a sample later than t_cam + tol (nothing closer can still arrive),
        # or when the wait budget is used up (late / silent topics then count as missing)
        if now_us() >= t_cam + self.max_wait_us:
            return True
        for c in self.caches.values():
            nt = c.newest_time()
            if nt is None or nt < t_cam + self.tol_us:
                return False
        return True

    def _run(self):
        while True:
            with self._cv:
                while not self._frames and not self._stop:
                    self._cv.wait(0.05)
                if not self._frames and self._stop:
                    return
                t_cam, info = self._frames[0]
            while not self._ready(t_cam):
                time.sleep(0.001)
            with self._cv:
                self._frames.popleft()
            self.wait_us.append(now_us() - t_cam)
            self._match(t_cam, info)

    def _match(self, t_cam, info):
        self.n_frames += 1
        sample = dict(frame=info, t_camera_us=t_cam, topics={})
        for name, cache in self.caches.items():
            hit = cache.closest(t_cam)
            st = self.stats[name]
            if hit is not None and abs(hit[0] - t_cam) <= self.tol_us:
                t, msg = hit
                st["matched"] += 1
                st["abs_err_us"].append(abs(t - t_cam))
                sample["topics"][name] = dict(status="ok", t_common_us=t, sync_error_us=t - t_cam, msg=msg)
            else:
                st["missing"] += 1
                err = None if hit is None else hit[0] - t_cam
                sample["topics"][name] = dict(status="missing", nearest_error_us=err)
        if self.on_sample:
            self.on_sample(sample)
