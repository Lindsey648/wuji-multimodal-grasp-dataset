| Trial | Sequence | Frames | Duration (s) | Camera fps | Dropped / corrupted frames | Tactile Hz (gaps) | Action frames | Stop | Min match rate | Tap offset tactile−video (ms) | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `tube_pinch` | `TUB001_0002_0000/2026-12-11-19-52-51` | 852 | 28.4 | 29.95 | 0 / 0 | 120.00 (0) | 502 | auto_close_double_tap | 100.0% | +20 ± 3 | pass |
| `tube_placement` | `TUB001_0001_0000/2026-12-11-20-25-48` | 1565 | 52.2 | 29.95 | 0 / 0 | 119.94 (3) | 1143 | stop_file | 100.0% | +19 ± 7 | pass |
| `alcohol_lamp_open` | `LMP001_0001_0000/2026-12-11-20-37-36` | 1386 | 46.2 | 29.95 | 0 / 0 | 120.00 (0) | 1032 | auto_close_double_tap | 100.0% | -3 ± 23 | pass |
| `cap_pinch` | `CAP001_0002_0000/2026-12-11-20-40-35` | 844 | 28.1 | 29.95 | 0 / 0 | 119.90 (3) | 555 | auto_close_double_tap | 100.0% | +2 ± 32 | pass |

| Sync error \|t_sensor − t_camera\| (ms) | `tactile` | `hand_joint_angles` | `hand_skeleton` | `tf` | `imu_raw/palm` |
|---|---|---|---|---|---|
| `tube_pinch` p95 / max | 3.96 / 4.16 | 3.96 / 6.11 | 3.97 / 6.23 | 0.88 / 1.29 | 0.88 / 1.29 |
| `tube_placement` p95 / max | 3.96 / 4.17 | 4.01 / 4.30 | 4.01 / 6.17 | 0.86 / 1.32 | 0.86 / 1.32 |
| `alcohol_lamp_open` p95 / max | 3.96 / 4.17 | 3.96 / 8.13 | 3.96 / 8.13 | 0.87 / 1.35 | 0.87 / 1.35 |
| `cap_pinch` p95 / max | 3.93 / 4.16 | 3.98 / 8.21 | 3.98 / 8.21 | 0.85 / 1.16 | 0.85 / 1.16 |
| mean over trials (mean error) | 2.06 | 2.07 | 2.07 | 0.35 | 0.35 |
