import json,subprocess,time
from pathlib import Path
from urllib.request import urlopen
import server
from webrtc_server import WebRTCSlot
server.FFMPEG=server.ffmpeg_path()
sample=Path('output/webrtc-synthetic-test.mp4').resolve()
subprocess.run([server.FFMPEG,'-hide_banner','-loglevel','error','-f','lavfi','-i','testsrc2=size=320x240:rate=15','-t','2','-an','-c:v','libx264','-pix_fmt','yuv420p','-y',str(sample)],check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
s=WebRTCSlot(0)
try:
 s.start({'ip':'Synthetic verification','password':''},sample)
 for i in range(25):
  time.sleep(.5)
  with urlopen('http://127.0.0.1:9997/v3/paths/list') as r:d=json.load(r)
  matches=[p for p in d['items'] if p['name']=='camera0' and p['ready']]
  if matches and s.count>1:
   print('Synthetic encoder test passed',matches[0]['tracks'],'health frames',s.count,flush=True)
   break
 else:raise RuntimeError('Synthetic WebRTC publisher did not become ready: '+str(s.status()))
 # Keep alive briefly for independent receiver validation.
 time.sleep(25)
finally:s.stop()
