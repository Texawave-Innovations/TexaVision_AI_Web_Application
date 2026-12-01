"""Local-only camera viewer. Python standard library + existing FFmpeg."""
import argparse, ipaddress, json, os, secrets, shutil, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from camera_protocol import Camera

ROOT=Path(__file__).resolve().parent
TOKEN=secrets.token_urlsafe(32)
PORT=8765
SLOTS=[]
FFMPEG=None

def ffmpeg_path():
    choices=[os.environ.get('CAMERA_FFMPEG',''),shutil.which('ffmpeg') or '',r'C:\Software\5inchENG\TURZX_V3.04_5inchENG\ffmpeg.exe']
    choices.extend(str(p) for p in (ROOT/'vendor'/'imageio_ffmpeg'/'binaries').glob('ffmpeg*.exe'))
    for p in choices:
        if p and Path(p).is_file():return p
    raise RuntimeError('FFmpeg not found. Set CAMERA_FFMPEG to your ffmpeg.exe path.')

class Slot:
    def __init__(self,index):
        self.index=index;self.lock=threading.RLock();self.control=threading.Lock()
        self.state='idle';self.message='Not connected';self.jpeg=None;self.updated=0
        self.count=0;self.info={};self.event=threading.Event();self.camera=None;self.process=None;self.worker=None
        self.mode='live';self.host=''
    def status(self):
        with self.lock:
            age=time.monotonic()-self.updated if self.updated else None
            state=self.state
            if state=='live' and (age is None or age>5):state='stalled'
            return dict(id=self.index,state=state,message=self.message,frames=self.count,age=round(age,1) if age is not None else None,host=self.host,mode=self.mode,**self.info)
    def stop(self):
        self.event.set()
        if self.camera:self.camera.close()
        p=self.process
        if p and p.poll() is None:
            p.terminate()
            try:p.wait(3)
            except subprocess.TimeoutExpired:p.kill();p.wait()
        if self.worker and self.worker is not threading.current_thread():self.worker.join(10)
        with self.lock:
            self.state='idle';self.message='Stopped';self.jpeg=None;self.updated=0
    def start(self,config, sample=None):
        with self.control:
            self.stop()
            if self.worker and self.worker.is_alive():raise RuntimeError('Previous stream is still stopping; try again shortly')
            self.event=threading.Event();self.count=0;self.info={};self.host=config['ip'];self.mode='recording' if sample else 'live'
            self.state='connecting';self.message='Opening recorded test' if sample else 'Connecting to camera'
            self.worker=threading.Thread(target=self.run,args=(config,sample),daemon=True);self.worker.start()
    def launch_decoder(self,codec='H265',sample=None):
        cmd=[FFMPEG,'-hide_banner','-loglevel','error']
        if sample:cmd+=['-re','-stream_loop','-1','-i',str(sample)]
        else:cmd+=['-f','hevc' if codec=='H265' else 'h264','-probesize','65536','-analyzeduration','0','-i','pipe:0']
        cmd+=['-an','-vf','fps=8','-q:v','5','-c:v','mjpeg','-f','image2pipe','pipe:1']
        p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),bufsize=0)
        self.process=p
        threading.Thread(target=self.read_jpegs,args=(p,),daemon=True).start()
        return p
    def read_jpegs(self,p):
        buf=bytearray()
        while not self.event.is_set():
            chunk=p.stdout.read(16384)
            if not chunk:break
            buf.extend(chunk)
            while True:
                start=buf.find(b'\xff\xd8');end=buf.find(b'\xff\xd9',max(start+2,0))
                if start<0:
                    if len(buf)>2:del buf[:-2]
                    break
                if end<0:
                    if start:del buf[:start]
                    break
                jpeg=bytes(buf[start:end+2]);del buf[:end+2]
                with self.lock:
                    self.jpeg=jpeg;self.updated=time.monotonic();self.count+=1
                    self.state='recording' if self.mode=='recording' else 'live'
                    self.message='Recorded test — not live' if self.mode=='recording' else 'Receiving camera video'
            if len(buf)>8*1024*1024:raise RuntimeError('Decoder frame too large')
    def run(self,c,sample):
        decoder=None;camera=None
        try:
            if sample:
                decoder=self.launch_decoder(sample=sample)
                while not self.event.wait(.5):
                    if decoder.poll() is not None:raise RuntimeError('Decoder exited')
                return
            camera=Camera(c['ip'],c['port']);self.camera=camera
            camera.connect(c['username'],c['password'],c['channel'],c['stream'],c.get('password_format','plain'))
            c['password']=''
            with self.lock:self.state='waiting';self.message='Connected; waiting for a video keyframe'
            started=time.monotonic();last_video=started
            while not self.event.is_set():
                frame=camera.next_video()
                if not frame:
                    if time.monotonic()-last_video>30:raise TimeoutError('No video received for 30 seconds')
                    continue
                if frame['channel']!=c['channel']:continue
                last_video=time.monotonic()
                if decoder is None:
                    if not frame['key']:
                        if time.monotonic()-started>45:raise TimeoutError('No keyframe received; restart the stream')
                        continue
                    with self.lock:self.info={k:frame[k] for k in ('codec','width','height','fps')}
                    decoder=self.launch_decoder(frame['codec'])
                if decoder.poll() is not None:raise RuntimeError('Video decoder stopped')
                # Raw unbuffered writes may be partial.
                data=memoryview(frame['payload'])
                while data:
                    written=decoder.stdin.write(data)
                    if not written:raise BrokenPipeError('Decoder input closed')
                    data=data[written:]
        except Exception as exc:
            if not self.event.is_set():
                if isinstance(exc,OSError) and (getattr(exc,'winerror',None)==10013 or getattr(exc,'errno',None) in (13,10013)):msg='Windows blocked this connector before it reached the camera. Run START-CAMERA-LIVE.cmd directly on your PC; this does not indicate a wrong password.'
                elif isinstance(exc,PermissionError):msg='Camera login was rejected. Check the device credentials. This login method may also require a compatibility adjustment.'
                elif isinstance(exc,(socket_timeout_types())):msg=('Camera accepted login but supplied no video. '+str(exc)) if self.state=='waiting' else f'No response from camera at {c.get("ip")}:{c.get("port",10000)}. Check that this is the camera’s current local IP, the camera and PC share a non-guest network, and router client isolation is off.'
                else:msg=str(exc)[:180] or type(exc).__name__
                with self.lock:self.state='error';self.message=msg;self.jpeg=None;self.updated=0
        finally:
            c['password']=''
            if camera:camera.close()
            if decoder:
                if decoder.poll() is None:decoder.terminate()
                try:decoder.wait(3)
                except subprocess.TimeoutExpired:decoder.kill();decoder.wait()
            self.camera=None

def socket_timeout_types():
    import socket
    return (TimeoutError,socket.timeout)

class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def allowed_host(self):return self.headers.get('Host') in (f'127.0.0.1:{PORT}',f'localhost:{PORT}')
    def respond(self,data,status=200,kind='application/json'):
        if kind=='application/json':data=json.dumps(data).encode()
        self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        self.end_headers();self.wfile.write(data)
    def do_GET(self):
        if not self.allowed_host():return self.respond({'error':'Invalid host'},403)
        path=urlsplit(self.path).path
        if path=='/':return self.respond((ROOT/'index.html').read_bytes(),kind='text/html; charset=utf-8')
        if path=='/api/status':return self.respond({'cameras':[s.status() for s in SLOTS]})
        if path=='/api/session':return self.respond({'token':TOKEN})
        if path.startswith('/frame/'):
            try:slot=SLOTS[int(path.rsplit('/',1)[1])];assert 0<=slot.index<4
            except (ValueError,IndexError,AssertionError):return self.respond({'error':'Unknown camera'},404)
            with slot.lock:
                fresh=slot.jpeg if slot.updated and time.monotonic()-slot.updated<=5 else None
            if not fresh:return self.respond({'error':'No fresh frame'},503)
            return self.respond(fresh,kind='image/jpeg')
        return self.respond({'error':'Not found'},404)
    def do_POST(self):
        if not self.allowed_host() or self.headers.get('X-Camera-Token')!=TOKEN:return self.respond({'error':'Reload the local page'},403)
        if self.headers.get('Origin') not in (f'http://127.0.0.1:{PORT}',f'http://localhost:{PORT}'):return self.respond({'error':'Origin not allowed'},403)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=8192:raise ValueError('Invalid request size')
            c=json.loads(self.rfile.read(size));index=c.get('id')
            if type(index) is not int or not 0<=index<4:raise ValueError('Unknown camera')
            slot=SLOTS[index]
            if self.path=='/api/stop':
                with slot.control:slot.stop()
                return self.respond({'ok':True})
            if self.path!='/api/start':return self.respond({'error':'Not found'},404)
            address=ipaddress.IPv4Address(c.get('ip',''))
            networks=[ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')]
            if not any(address in n for n in networks):raise ValueError('Use the camera’s private local IPv4 address')
            for field,lo,hi in [('port',1,65535),('channel',0,15),('stream',0,1)]:
                if type(c.get(field)) is not int or not lo<=c[field]<=hi:raise ValueError('Invalid '+field)
            for field in ('username','password'):
                if not isinstance(c.get(field),str) or len(c[field].encode())>1023:raise ValueError('Invalid '+field)
            slot.start(c);return self.respond({'ok':True})
        except (ValueError,TypeError,KeyError) as exc:return self.respond({'error':str(exc)},400)
        except RuntimeError as exc:return self.respond({'error':str(exc)},409)

def main():
    global PORT,FFMPEG,SLOTS
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--open-browser',action='store_true');parser.add_argument('--test-recording',type=Path);args=parser.parse_args();PORT=args.port
    FFMPEG=ffmpeg_path();SLOTS=[Slot(i) for i in range(4)]
    if args.test_recording:SLOTS[0].start({'ip':'Recorded test','password':''},args.test_recording.resolve())
    try:server=Server(('127.0.0.1',PORT),Handler)
    except OSError:
        print(f'Port {PORT} is unavailable. Close another Camera Live window or choose --port.',flush=True);return
    if args.open_browser:
        import webbrowser
        threading.Timer(.5,lambda:webbrowser.open(f'http://127.0.0.1:{PORT}')).start()
    print(f'Camera Live: http://127.0.0.1:{PORT}',flush=True)
    print('Keep this window open. Stop with Ctrl+C. Passwords are not saved.',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:
        server.server_close()
        for s in SLOTS:s.stop()
if __name__=='__main__':main()
