# KP2P: what is blocked and what is needed

## Status
Both cameras accept TCP connections on **port 10000**, but **no verified documentation or
open-source client for Jooan's "KP2P" protocol was found** (searches only turned up the related but
different PPPP/TUTK families). The backend therefore does **not** fake a handshake: the KP2P adapter
only checks reachability and reports `ERROR: video protocol not implemented`.
An open TCP port is not proof that video can be pulled.

## Fastest path: enable RTSP / ONVIF in the app
Many Jooan firmwares have a switch (look in the camera's settings in True Cloud, e.g. "ONVIF",
"RTSP", "Third-party / NVR access", or a device password). If you find one:
1. Enable it and note the username/password it shows.
2. Put them in `backend\.env` (`CAM1_USER`, `CAM1_PASSWORD`, ...).
3. In `backend\config\cameras.yaml` set `protocol: rtsp` for that camera (adjust `rtsp.path`).
4. Restart (`STOP-CCTV.cmd`, `START-CCTV.cmd`). The RTSP adapter is already implemented and tested.
Check with `.venv\Scripts\python.exe scripts\diagnose.py` - TCP 554 should show `open`.

## If there is no RTSP option: capture your own app's traffic
Only capture traffic of **your own cameras and your own app**.
1. Install Wireshark (+ Npcap) on the laptop, or capture on the phone with a tool such as PCAPdroid.
2. Make sure the phone and the camera are on the same Wi-Fi so the app uses the LAN path.
3. Start a capture filtered on the camera IP, e.g. `ip.addr == <camera-ip>`
   (find the current IP with `scripts\diagnose.py`).
4. Open the camera in True Cloud for ~30 s, then stop. Repeat for the second camera
   (they have different firmware and may differ).
5. Save the `.pcapng` files and share them. **Do not** share any password that appears in them;
   we only need the message structure (handshake, auth, media framing, codec).
6. With the capture, the handshake can be analysed and a real `Kp2pAdapter` written
   (decode H.264/H.265 -> FFmpeg -> MediaMTX). If the payload is encrypted with a per-device key, a
   legitimate local implementation may not be feasible and RTSP/ONVIF (or a different camera) would be the route.

Note: UDP traffic, not just TCP 10000, is likely involved; capture everything to/from the camera IP.
