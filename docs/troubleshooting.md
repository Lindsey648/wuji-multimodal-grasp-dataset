# Troubleshooting (hardware and setup notes from data collection)

## The glove is "not found" or "unroutable"

The Wuji gloves talk UDP on a static subnet (here `192.168.1.100`–`101:50001`). The PC needs an address on that subnet, on the interface that leads to the glove switch. Without sudo, NetworkManager usually still allows a **user-owned, unsaved** profile:

```bash
nmcli connection add type ethernet ifname <iface> con-name wuji-glove-tmp \
  connection.permissions "user:$USER" ipv4.method manual ipv4.addresses 192.168.1.200/24 \
  ipv4.never-default yes ipv6.method link-local connection.autoconnect no save no
nmcli connection up wuji-glove-tmp       # re-run after unplugging the cable (the link falls back to DHCP)
wuji device list                          # both gloves should be "reachable"
```

- **Profile is in memory only:** it disappears at reboot.
- **Glove still missing:** a glove that does not answer a ping or the IPv6 all-nodes ping on a known-good port and cable is not on the network. Check its power and link LEDs.

## Green rows / flashing green frames in the ZED video

These are USB transfer errors. The kernel `uvcvideo` driver (`nodrop=1`) hands damaged frames to the application.

On the laptop used here, the corruption rate depended on bandwidth:

| Mode | Corrupted frames |
|---|---|
| 720p | 25–78% |
| 1080p | 98% |
| **VGA** | **0%** |

Record with `--camera zed:vga` (the default) unless a better USB 3 cable or port removes the errors. `processing/verify_session.py` counts and lists corrupted frames, and the verdict fails above 1%.

## ZED shows only `2b03:f681` (HID) at 12M, with no `/dev/video*`

The USB 3 lanes are not connecting. Try the cable the other way round, another USB 3 cable, or another port, without hubs. Success shows `2b03:f682 … 5000M` in `lsusb -t`.

## The opening double tap is missed

The online detector logs every candidate to `<session>/tap_events.jsonl`. `capture/trial_workflow.py` re-runs the detector offline on the full streams after each recording. If a recording did not stop by itself, type `stop` (`trial_workflow.py stop`); the offline pass usually recovers all four taps.

## No ZED SDK or GPU

Not needed. The ZED Mini is read as a plain UVC camera, and its factory calibration is downloaded by serial (`calibration/fetch_zed_calibration.py`). Depth is not computed.
