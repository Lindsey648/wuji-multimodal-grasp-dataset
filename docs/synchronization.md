# Real-time synchronization: method details

Source: `synchronization/sync_core.py`, used by `capture/record_sync.py`.

## Design: `message_filters`, specialised to a reference camera

The design follows ROS 2 [`message_filters`](https://github.com/ros2/message_filters/blob/rolling/doc/index.rst):

| `message_filters` | Here |
|---|---|
| `Cache` (time-ordered buffer of the last N messages of a topic) | `TopicCache`: a bounded, time-sorted deque (about 3 s) of `(t_common_us, msg)` per topic, thread-safe. Out-of-order stamps are inserted in order and counted. |
| `ApproximateTimeSynchronizer` (searches for the best-matching set across all topics) | `CameraRefSynchronizer`: **every RGB frame is the anchor**. For each topic it takes `argmin_s \|t_s − t_camera\|` from the cache. |
| Slop / `max_interval_duration` | `--tolerance-ms` (default **10 ms**). A topic whose nearest sample is farther away is marked `missing` for that frame, and the frame is still emitted. |

Using the camera as the anchor guarantees exactly one synchronized sample per image, and no image is dropped because one sensor is late. The search the ROS synchronizer does over all topics is unnecessary when one stream (30 Hz) is much slower than the others (120–800 Hz).

## Waiting rule

A frame stamped `t_c` is emitted when:
- every topic already has a sample with `t ≥ t_c + tolerance`, so no closer sample can still arrive; **or**
- `--max-wait-ms` (default 40 ms) has passed on the host clock.

Measured: the wait is 24–30 ms median and 32–36 ms at p95, dominated by the `tf` topic arriving about 12 ms late.

Occasionally (1 of 1811 frames in one trial) a closer `tf` sample arrives after the wait budget. The emitted sample is then up to 1 ms from optimal but still within tolerance. `processing/verify_session.py` recomputes every match offline and reports these cases.

## One clock for everything

| Stream | Original stamp | Mapping to the common clock (host `CLOCK_REALTIME`, epoch µs) |
|---|---|---|
| Wuji topics | `header.timestamp_us` (`tf`: `transforms[0].timestamp_us`), already host epoch µs | Offset 0, **verified** over a 2 s warm-up: `host_rx − stamp` must be small and positive (≤ `--max-latency-ms`). Otherwise the offset = min(rx − stamp). The check is repeated over the whole recording. |
| ZED Mini (V4L2) | Kernel buffer timestamp, `CLOCK_MONOTONIC`, set by `uvcvideo` at start of frame | `t = t_mono + (CLOCK_REALTIME − CLOCK_MONOTONIC)`, the offset sampled at **every frame** (bracketed, < 15 µs). Its drift over a session is reported (14–38 µs in the four trials). |

Every synchronized sample keeps:
- the original stamp (`t_original_us`);
- the common-clock stamp;
- the signed error `t_sample − t_camera`.

The raw streams keep `host_rx_us` for every message.

## What the stamps mean physically

- **V4L2:** the stamp marks the *start of the USB transfer*, not mid-exposure.
- **Wuji:** the stamp is taken after on-glove sensing and processing.

The combined delay is visible in the tap check: tactile impact minus the video contact frame.

| Trial | Delay | Interpretation |
|---|---|---|
| `tube_pinch` | **+20 ± 3 ms** | Systematic delay |
| Other trials | −3 to +19 ms, SD up to 32 ms | Single-frame (±17 ms) quantization dominates |

The dataset keeps the raw clock relation. Correct for this delay when aligning physical events.
