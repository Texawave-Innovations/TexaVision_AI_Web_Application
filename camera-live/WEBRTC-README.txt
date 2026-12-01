MECH ROOM WEBRTC

Start:
1. Double-click START-MECH-WEBRTC.cmd.
2. Open http://127.0.0.1:8768/.
3. Confirm the camera IP (last successful connection: <camera-ip>).
4. Enter its device credentials, choose the correct password format, and click Start WebRTC.
5. Keep the launcher running. Ctrl+C stops the camera connector and its MediaMTX process.

VS Code / PowerShell:
Set-Location "C:\Users\Texa_PC_02\Downloads\camera-live"
& "$env:USERPROFILE\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" .\webrtc_server.py --port 8768 --open-browser

Other PCs need Python 3.10+, FFmpeg and the included Windows x64 MediaMTX runtime. Set CAMERA_PYTHON and CAMERA_FFMPEG to valid executable paths where needed. The camera must be reachable from that PC.

Architecture:
Camera -> existing custom Python camera protocol -> FFmpeg H264 baseline -> local RTSP publish -> MediaMTX -> encrypted WebRTC browser video.
There is no HLS output and no JPEG polling in the WebRTC page. The encoder makes one small internal health image per second; those images are not the browser video feed.

Files:
webrtc_server.py: separate server reusing server.py and camera_protocol.py.
webrtc.html: Mech Room player and credential form (camera slot index 1).
mediamtx-local.yml: local-only media service settings.
media-runtime/mediamtx.exe: official MediaMTX v1.21.1 Windows x64.
START-MECH-WEBRTC.cmd: launches both services.
Existing server.py, index.html and START-CAMERA-LIVE.cmd retain the JPEG viewer.

Local ports:
8768 HTTP viewer; 8554 TCP RTSP publisher; 8889 HTTP WebRTC signaling/player;
8189 UDP WebRTC media; 9997 media control API. All bind only to 127.0.0.1.
This is a local prototype, not authenticated remote ERP deployment. No public-camera exposure or firewall changes are configured. Passwords are not saved. Audio is not implemented.

Validation on 24 September 2026:
- Official release archive matched published SHA256:
faa97974861eb75a68b5aa326c78e7e7a6f670b5ef191bace78e715130381f23
- A synthetic pattern passed the H264 encoder/publisher and internal health checks, then stopped.
- Camera at <camera-ip> published 640x360 H264; input reported 15 FPS.
- Browser WebRTC peer connection established on camera1, with outbound RTP video packets and inbound RTCP feedback.
- Synthetic verification is separate from the real camera stream; it is not displayed as Mech Room.

Troubleshooting:
- Port in use: close an older WebRTC launcher; this launcher refuses to take over occupied media ports.
- Login rejected: verify this camera's credential and format. Do not reuse ElectricalRoom credentials.
- Video available but player blank: use Reconnect player and check its embedded error. Then check webrtc-media.log.
- Connector offline: restart the WebRTC launcher.
- Encoder or startup error: check the terminal, webrtc-server-error.log and webrtc-media.log.
- Camera IP changes: update Camera IP before starting. Use an approved DHCP reservation for a stable address.

References:
https://mediamtx.org/docs/publish/ffmpeg
https://mediamtx.org/docs/read/web-browsers
https://github.com/bluenviron/mediamtx/releases/tag/v1.21.1
The media-runtime folder includes the upstream license.
