CAMERA LIVE — LOCAL HTML VIEWER

VS Code:
- Open this folder, then open START-CAMERA-LIVE.cmd and click the Run triangle.
- From anywhere in this workspace, Ctrl+Shift+B runs the Start Camera Live task.
- The connector runs in the VS Code terminal. Press Ctrl+C there to stop it.
- Batch Runner is already installed on this PC; .cmd and .bat files are associated with batch syntax.
- Startup is manual; opening the folder does not start a camera connection.

1. Extract all files into one folder on this Windows PC.
2. Double-click START-CAMERA-LIVE.cmd.
3. Open http://127.0.0.1:8765 (refresh once if the browser opened before the connector).
4. Enter the camera IP address and device password and click Start live view.
5. Keep the launcher window open. Stop streams on the page; Ctrl+C in the launcher shuts down the connector.

No installation or standalone DLL download is required on this PC. The launcher uses the existing bundled Python and FFmpeg already found on the PC. On another PC, use Python 3.10+ and FFmpeg, set CAMERA_FFMPEG to the ffmpeg.exe path, and run python server.py.

What was tested:
- Camera packets from the real saved capture parse into H.265 frames.
- Extracted H.265 decodes with the existing FFmpeg.
- Local browser output is tested using an explicitly labelled recorded sample.

What remains unverified:
- A live connection and login from this connector to the camera. This session's network permissions prevent that test.
- The 140/141 login packet layout comes from the capture. MD5(password) is an inferred transformation, not yet confirmed against the live device. An authentication failure can therefore mean connector incompatibility, not necessarily a wrong password. Do not keep retrying the same rejected password.
- Other models, firmware versions and camera channels have not been tested.

Current connection:
Camera <camera-ip>:10000, WebSocket /index.html, device model T18184-A, firmware 4.9.38.1. Video payload is H.265; this viewer converts it to JPEG images for the browser (up to 6 updates/sec). Video only, no audio.

The listener binds only to 127.0.0.1. It does not expose cameras to the Internet, alter firewall/router settings, save passwords, record video, or contact cloud servers. A hosted website cannot use this local viewer directly. It needs a separate authenticated remote-access design.

Troubleshooting:
- Offline connector: keep the launcher window open and refresh the page.
- Address already in use: close the older connector, or run server.py --port 8766 and use that port.
- Access/login rejected: confirm the camera plays in TrueCloud and use the camera's device credentials. A cloud-account password may be different.
- Waiting for keyframe: allow up to 45 seconds, then stop. Avoid opening many concurrent sessions on the camera.
- Other cameras: enter their own IP and credentials. The current protocol supports only matching devices, not arbitrary cameras.

Files contain no captured credentials. The login implementation and frame parser were written from this task's packet captures. Protocol comparison reference:
https://github.com/TomasReiff/jooan-kp2p-rtsp-bridge/blob/main/jooan_kp2p_rtsp_bridge/app/kp2p_ws_client.py
No code from that repository is bundled.

Local diagnostic update:
- Current camera address: <camera-ip>; channel 0 is accepted; channel 1 returns unavailable.
- The saved TrueCloud credential was accepted using the Saved TrueCloud credential password format. Credentials are not saved in this project.
- The connector now answers camera keep-alive requests and sends periodic keep-alives while waiting for video.
- Successful login does not confirm video availability: the camera has acknowledged stream requests but returned no video during the live tests.
- The launcher now locates bundled Python under the current Windows user profile. FFmpeg is installed locally under vendor.
