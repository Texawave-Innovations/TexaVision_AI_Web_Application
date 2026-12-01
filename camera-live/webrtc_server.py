"""Local WebRTC viewer. Reuses the camera protocol without modifying the JPEG app."""
import ast
import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from urllib.request import urlopen
import server as base

ROOT=base.ROOT
REPAIRED_AI_RUNTIME=ROOT/'ai-runtime-repaired'
AI_RUNTIME=(REPAIRED_AI_RUNTIME if (REPAIRED_AI_RUNTIME/'onnxruntime'/'__init__.py').is_file()
            else ROOT/'ai-runtime')
if AI_RUNTIME.is_dir():
    sys.path.insert(0,str(AI_RUNTIME))

class FireDetector:
    """Fire/smoke inference and short-term track confirmation for camera frames."""
    def __init__(self):
        configured=os.environ.get('CAMERA_FIRE_MODEL','').strip()
        default_model=ROOT/'fire-smoke.onnx'
        self.model_path=Path(configured).expanduser() if configured else (default_model if default_model.is_file() else None)
        if self.model_path and not self.model_path.is_absolute():
            self.model_path=(ROOT/self.model_path).resolve()
        self.model=None;self.engine=None;self.model_names={}
        self.status='Fire/smoke model not configured'
        self.last_result={'label':'unavailable','confidence':0.0,'alert':False,'tracks':[]}
        self.confidence_thresholds={
            'fire':float(os.environ.get('CAMERA_FIRE_CONFIDENCE','.90')),
            'flame':float(os.environ.get('CAMERA_FIRE_CONFIDENCE','.90')),
            'smoke':float(os.environ.get('CAMERA_SMOKE_CONFIDENCE','.88')),
        }
        self.track_window=max(3,int(os.environ.get('CAMERA_FIRE_TRACK_WINDOW','5')))
        self.track_hits_required=min(self.track_window,max(1,int(os.environ.get('CAMERA_FIRE_TRACK_HITS','4'))))
        self.minimum_activity=float(os.environ.get('CAMERA_FIRE_MIN_ACTIVITY','.06'))
        self.track_history={};self.activity_history={};self.track_signatures={}
        self.lock=threading.Lock()
        self.inference_lock=threading.Lock()
        if self.model_path:
            if not self.model_path.is_file():
                self.status='Model file not found: '+str(self.model_path)
                return
            try:
                if self.model_path.suffix.lower()=='.onnx':
                    import onnxruntime as ort
                    self.model=ort.InferenceSession(str(self.model_path),providers=['CPUExecutionProvider'])
                    self.engine='onnx'
                    self.input_name=self.model.get_inputs()[0].name
                    shape=self.model.get_inputs()[0].shape
                    if len(shape)!=4 or shape[1]!=3 or not isinstance(shape[2],int) or not isinstance(shape[3],int):
                        raise ValueError('Expected a fixed-size NCHW ONNX image input')
                    self.input_height,self.input_width=shape[2],shape[3]
                    raw_names=self.model.get_modelmeta().custom_metadata_map.get('names','')
                    self.model_names={int(k):str(v) for k,v in ast.literal_eval(raw_names).items()}
                else:
                    from ultralytics import YOLO
                    self.model=YOLO(str(self.model_path))
                    self.engine='ultralytics'
                    raw_names=self.model.names
                    self.model_names={int(k):str(v) for k,v in raw_names.items()} if isinstance(raw_names,dict) else dict(enumerate(map(str,raw_names)))
                labels={value.lower() for value in self.model_names.values()}
                if not labels.intersection({'fire','flame','smoke'}):
                    self.model=None
                    self.status='Model has no fire/flame/smoke classes'
                else:
                    self.status='Fire/smoke model loaded; waiting for video'
            except Exception as exc:
                self.model=None
                self.status='AI runtime/model unavailable: '+str(exc)[:160]
        self.previous_tracks=[]
        self.next_track_id=1
    def _onnx_detections(self,frame,cv2,np):
        height,width=frame.shape[:2]
        scale=min(self.input_width/width,self.input_height/height)
        resized_w,resized_h=round(width*scale),round(height*scale)
        resized=cv2.resize(frame,(resized_w,resized_h),interpolation=cv2.INTER_LINEAR)
        pad_x=(self.input_width-resized_w)//2;pad_y=(self.input_height-resized_h)//2
        canvas=cv2.copyMakeBorder(resized,pad_y,self.input_height-resized_h-pad_y,
                                  pad_x,self.input_width-resized_w-pad_x,
                                  cv2.BORDER_CONSTANT,value=(114,114,114))
        tensor=cv2.cvtColor(canvas,cv2.COLOR_BGR2RGB).transpose(2,0,1)[None].astype(np.float32)/255.0
        raw=self.model.run(None,{self.input_name:tensor})[0]
        pred=np.asarray(raw).squeeze()
        if pred.ndim!=2:raise ValueError('Unsupported ONNX detection output shape')
        class_count=len(self.model_names)
        if pred.shape[0] in (4+class_count,5+class_count):pred=pred.T
        if pred.shape[1] not in (4+class_count,5+class_count):
            raise ValueError('Model output does not match its class metadata')
        boxes=[];scores=[];labels=[];frame_boxes=[]
        for row in pred:
            if row.shape[0]==4+class_count:
                class_scores=row[4:]
            else:
                class_scores=row[5:] * row[4]
            class_id=int(np.argmax(class_scores));confidence=float(class_scores[class_id])
            label=self.model_names.get(class_id,'').lower()
            if label not in ('fire','flame','smoke') or confidence<self.confidence_thresholds[label]:continue
            cx,cy,bw,bh=[float(v) for v in row[:4]]
            x1=max(0.0,(cx-bw/2-pad_x)/scale);y1=max(0.0,(cy-bh/2-pad_y)/scale)
            x2=min(float(width),(cx+bw/2-pad_x)/scale);y2=min(float(height),(cy+bh/2-pad_y)/scale)
            if x2<=x1 or y2<=y1:continue
            boxes.append([int(x1),int(y1),int(x2-x1),int(y2-y1)])
            frame_boxes.append([x1,y1,x2,y2]);scores.append(confidence);labels.append(label)
        keep=cv2.dnn.NMSBoxes(boxes,scores,.35,.45) if boxes else []
        indexes=np.asarray(keep).reshape(-1).tolist() if len(keep) else []
        return [{'label':labels[i],'confidence':scores[i],'box':frame_boxes[i]} for i in indexes]
    def _filter_scene_confusers(self,detected,frame,cv2,np):
        """Reject smoke boxes dominated by colored subjects and white glare."""
        height,width=frame.shape[:2]
        accepted=[]
        for item in detected:
            x1,y1,x2,y2=[int(round(v)) for v in item['box']]
            x1=max(0,min(width-1,x1));x2=max(x1+1,min(width,x2))
            y1=max(0,min(height-1,y1));y2=max(y1+1,min(height,y2))
            roi=frame[y1:y2,x1:x2]
            if roi.size==0:continue
            hsv=cv2.cvtColor(roi,cv2.COLOR_BGR2HSV)
            saturation=hsv[:,:,1];value=hsv[:,:,2]
            colorful_fraction=float(np.mean((saturation>85)&(value>55)))
            white_glare_fraction=float(np.mean((value>245)&(saturation<45)))
            clipped_fraction=float(np.mean(value>=245))
            gray=cv2.cvtColor(roi,cv2.COLOR_BGR2GRAY)
            gray_spread=float(np.std(gray))
            box_h=y2-y1;box_w=x2-x1
            tall_person_shape=(box_h>height*.28 and box_h/max(1,box_w)>1.65)
            if item['label']=='smoke':
                # Smoke is usually low-chroma. A colored human/clothing region is
                # a common smoke false positive, so discard strongly chromatic boxes.
                if colorful_fraction>.24 or tall_person_shape:
                    continue
            elif item['label'] in ('fire','flame'):
                # White glare and flat clipped bright regions are common fire
                # false positives; real flame boxes normally retain texture.
                if white_glare_fraction>.55 or (clipped_fraction>.70 and gray_spread<24):
                    continue
            accepted.append(item)
        return accepted
    @staticmethod
    def _iou(a,b):
        x1=max(a[0],b[0]);y1=max(a[1],b[1]);x2=min(a[2],b[2]);y2=min(a[3],b[3])
        intersection=max(0,x2-x1)*max(0,y2-y1)
        area_a=max(0,a[2]-a[0])*max(0,a[3]-a[1]);area_b=max(0,b[2]-b[0])*max(0,b[3]-b[1])
        return intersection/(area_a+area_b-intersection) if area_a+area_b>intersection else 0.0
    def _assign_tracks(self,detected):
        available=set(range(len(self.previous_tracks)))
        active=[]
        for item in detected:
            best=None;best_iou=.30
            for index in available:
                old=self.previous_tracks[index]
                if old['label']!=item['label']:continue
                overlap=self._iou(old['box'],item['box'])
                if overlap>best_iou:best=index;best_iou=overlap
            if best is None:
                track_id=self.next_track_id;self.next_track_id+=1
            else:
                track_id=self.previous_tracks[best]['track_id'];available.remove(best)
            item['track_id']=track_id;item['confidence']=round(float(item['confidence']),3)
            active.append({'track_id':track_id,'label':item['label'],'box':item['box'],'misses':0})
        for index in available:
            old=self.previous_tracks[index]
            if old.get('misses',0)<2:
                active.append({**old,'misses':old.get('misses',0)+1})
        self.previous_tracks=active
        return detected
    def _confirm_tracks(self,detected,frame,cv2,np):
        current_ids={item['track_id'] for item in detected}
        active_ids={item['track_id'] for item in self.previous_tracks}
        detections_by_id={item['track_id']:item for item in detected}
        for track_id in active_ids:
            hits=self.track_history.setdefault(track_id,deque(maxlen=self.track_window))
            activity=self.activity_history.setdefault(track_id,deque(maxlen=self.track_window))
            hits.append(track_id in current_ids)
            item=detections_by_id.get(track_id)
            if item is None:
                activity.append(False)
                continue
            x1,y1,x2,y2=[int(v) for v in item['box']]
            crop=frame[max(0,y1):max(0,y2),max(0,x1):max(0,x2)]
            signature=None
            if crop.size:
                gray=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
                signature=cv2.resize(gray,(32,32),interpolation=cv2.INTER_AREA)
                signature=cv2.normalize(signature,None,0,255,cv2.NORM_MINMAX)
            previous=self.track_signatures.get(track_id)
            changed=False
            if signature is not None and previous is not None:
                delta=np.mean(np.abs(signature.astype(np.float32)-previous.astype(np.float32)))/255.0
                changed=delta>=self.minimum_activity
            activity.append(changed)
            if signature is not None:self.track_signatures[track_id]=signature
            activity_required=3 if item['label'] in ('fire','flame') else 2
            item['confirmed']=(sum(hits)>=self.track_hits_required and
                               sum(activity)>=activity_required)
        for track_id in list(self.track_history):
            if track_id not in active_ids:
                self.track_history.pop(track_id,None);self.activity_history.pop(track_id,None)
                self.track_signatures.pop(track_id,None)
        return detected
    def analyze(self,jpeg):
        if not self.model:
            return
        try:
            import cv2
            import numpy as np
            frame=cv2.imdecode(np.frombuffer(jpeg,dtype=np.uint8),cv2.IMREAD_COLOR)
            if frame is None:
                raise ValueError('Could not decode an inference frame')
            with self.inference_lock:
                if self.engine=='onnx':
                    detected=self._onnx_detections(frame,cv2,np)
                else:
                    result=self.model.track(frame,verbose=False,conf=.35,persist=True,tracker='bytetrack.yaml')[0]
                    detected=[]
                    for box in result.boxes:
                        label=str(result.names[int(box.cls[0])]).lower()
                        if label not in ('fire','flame','smoke'):continue
                        confidence=float(box.conf[0])
                        if confidence<self.confidence_thresholds[label]:continue
                        detected.append({'label':label,'confidence':float(box.conf[0]),
                                         'track_id':int(box.id[0]) if box.id is not None else None,
                                         'box':[float(v) for v in box.xyxy[0].tolist()],
                                         'confirmed':False})
                detected=self._filter_scene_confusers(detected,frame,cv2,np)
                detected=self._assign_tracks(detected)
                detected=self._confirm_tracks(detected,frame,cv2,np)
            with self.lock:
                confirmed=any(item['confirmed'] for item in detected)
                self.last_result={'label':detected[0]['label'] if detected else 'clear',
                                  'confidence':max((item['confidence'] for item in detected),default=0.0),
                                  'alert':confirmed,'tracks':detected,
                                  'width':int(frame.shape[1]),'height':int(frame.shape[0])}
                self.status=('Fire/smoke alert' if confirmed else
                             'Candidate; checking same-target persistence and motion' if detected else
                             'Monitoring for fire/smoke')
        except Exception as exc:
            with self.lock:
                self.status='Inference error: '+str(exc)[:160]
                self.last_result={'label':'error','confidence':0.0,'alert':False,'tracks':[]}
    def snapshot(self):
        with self.lock:
            result=dict(self.last_result)
            result['tracks']=[dict(track) for track in result.get('tracks',[])]
            return {'ai_status':self.status,'fire_detection':result}

FIRE_DETECTOR=FireDetector()

class WebRTCSlot(base.Slot):
    def __init__(self,index):
        super().__init__(index)
        self.ai_lock=threading.Lock()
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
                # Run inference away from the FFmpeg pipe reader so video cannot stall.
                if self.ai_lock.acquire(blocking=False):
                    threading.Thread(target=self._analyze_frame,args=(jpeg,),daemon=True).start()
            if len(buf)>8*1024*1024:raise RuntimeError('Decoder frame too large')
    def _analyze_frame(self,jpeg):
        try:FIRE_DETECTOR.analyze(jpeg)
        finally:self.ai_lock.release()
    def launch_decoder(self, codec='H265', sample=None):
        cmd=[base.FFMPEG,'-hide_banner','-loglevel','error']
        if sample: cmd+=['-re','-stream_loop','-1','-i',str(sample)]
        else: cmd+=['-f','hevc' if codec=='H265' else 'h264','-probesize','65536','-analyzeduration','0','-i','pipe:0']
        # H264 baseline without B frames for browser interoperability.
        cmd+=['-map','0:v:0','-an','-vf','fps=15,scale=trunc(iw/2)*2:trunc(ih/2)*2',
              '-c:v','libx264','-profile:v','baseline','-pix_fmt','yuv420p',
              '-preset','ultrafast','-tune','zerolatency','-bf','0','-g','15',
              '-keyint_min','15','-sc_threshold','0','-crf','25',
              '-f','rtsp','-rtsp_transport','tcp',f'rtsp://127.0.0.1:8554/camera{self.index}',
              # Low-rate inference frames remain independent from browser WebRTC video.
              '-map','0:v:0','-an','-vf','fps=2,scale=640:-2',
              '-c:v','mjpeg','-q:v','8','-f','image2pipe','pipe:1']
        p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),bufsize=0)
        self.process=p
        threading.Thread(target=self.read_jpegs,args=(p,),daemon=True).start()
        return p
    def status(self):
        d=super().status()
        d.update(FIRE_DETECTOR.snapshot())
        if d['state'] not in ('live','recording'):
            d['fire_detection']={'label':'unavailable','confidence':0.0,'alert':False,'tracks':[]}
            if FIRE_DETECTOR.model:
                d['ai_status']='AI ready; waiting for live video'
        d['delivery']='webrtc'
        d['player_url']=f'http://127.0.0.1:8889/camera{self.index}?autoplay=true&muted=true'
        # Distinguish a live camera publisher from an attached browser player.
        # The stream can stay live even after the browser's WebRTC peer has closed.
        d['viewer_connected']=False
        try:
            with urlopen('http://127.0.0.1:9997/v3/paths/list',timeout=.35) as response:
                paths=json.loads(response.read().decode('utf-8')).get('items',[])
            path=next((entry for entry in paths if entry.get('name')==f'camera{self.index}'),None)
            readers=path.get('readers',[]) if path else []
            d['viewer_connected']=any(reader.get('type')=='webRTCSession' for reader in readers)
        except (OSError,ValueError,StopIteration):
            pass
        if d['state']=='live':d['message']='Video available for WebRTC playback'
        return d

class WebRTCHandler(base.Handler):
    def do_GET(self):
        if self.path.split('?',1)[0]=='/':
            if not self.allowed_host():return self.respond({'error':'Invalid host'},403)
            return self.respond((ROOT/'webrtc.html').read_bytes(),kind='text/html; charset=utf-8')
        return super().do_GET()
    def send_header(self,key,value):
        if key.lower()=='content-security-policy':
            value="default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-src http://127.0.0.1:8889; img-src 'self' data:; frame-ancestors 'none'"
        return super().send_header(key,value)

def main():
    exe=ROOT/'media-runtime'/'mediamtx.exe'
    if not exe.is_file():raise RuntimeError('MediaMTX missing. See WEBRTC-README.txt.')
    # Refuse to interfere with any already running media services.
    for port,kind in [(8554,socket.SOCK_STREAM),(8889,socket.SOCK_STREAM),(9997,socket.SOCK_STREAM),(8189,socket.SOCK_DGRAM)]:
        with socket.socket(socket.AF_INET,kind) as probe:
            probe.bind(('127.0.0.1',port))
    log=open(ROOT/'webrtc-media.log','a',encoding='utf-8')
    media=subprocess.Popen([str(exe),str(ROOT/'mediamtx-local.yml')],cwd=str(ROOT),stdout=log,stderr=log,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        ready=False
        for _ in range(30):
            if media.poll() is not None:raise RuntimeError('MediaMTX failed. Check webrtc-media.log.')
            try:
                with urlopen('http://127.0.0.1:9997/v3/paths/list',timeout=.5) as r:
                    if r.status==200:ready=True;break
            except OSError:time.sleep(.1)
        if not ready:raise RuntimeError('MediaMTX did not become ready.')
        base.Slot=WebRTCSlot
        base.Handler=WebRTCHandler
        if '--port' not in sys.argv and not any(a.startswith('--port=') for a in sys.argv):sys.argv+=['--port','8768']
        base.main()
    finally:
        if media.poll() is None:
            media.terminate()
            try:media.wait(5)
            except subprocess.TimeoutExpired:media.kill();media.wait()
        log.close()

if __name__=='__main__':main()
