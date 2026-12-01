"""Capture-derived T18184-A LAN protocol. No cloud discovery or credentials stored."""
import base64, hashlib, os, secrets, socket, struct, time, threading

MAGIC = bytes.fromhex('abbccdde')
TRANSPORT = bytes.fromhex('cefaeffe')
OPEN = bytes.fromhex('d9ffcc028c38eed2d199ac6026947fae')
OPEN_OK = bytes.fromhex('96d5390d12fcbe8f4790d932ccd849f3')
MAX_MESSAGE = 8 * 1024 * 1024

def u32(n): return struct.pack('<I', n)

def wrap(command, sid, payload):
    # Observed version word is 00 00 00 01, not little-endian 1.
    return MAGIC + u32(command) + b'\x00\x00\x00\x01' + u32(0) + u32(sid) + bytes(8) + u32(len(payload)) + payload

def api(command, ticket, payload):
    return b'P2PK' + u32(1) + u32(ticket) + u32(command) + u32(0) + u32(len(payload)) + payload

def video_packet(message):
    if len(message) < 32 or message[:4] != MAGIC: return None
    size = int.from_bytes(message[28:32], 'little')
    if size != len(message) - 32: raise ValueError('Incomplete camera message')
    body = message[32:]
    if body[:4] != b'NARF' or len(body) < 104 or body[40:44] != b'MARF': return None
    kind, channel = struct.unpack_from('<II', body, 64)
    if kind not in (1, 2): return None
    codec = body[72:80].split(b'\0')[0].decode('ascii', 'replace')
    fps, width, height = struct.unpack_from('<III', body, 80)
    if codec not in ('H264', 'H265'): raise ValueError('Unsupported camera codec')
    # In this device's capture the Annex B payload starts at body offset 104.
    data = body[104:]
    if not (data.startswith(b'\0\0\0\1') or data.startswith(b'\0\0\1')):
        return None
    return {'codec':codec,'fps':fps,'width':width,'height':height,'key':kind==1,'channel':channel,'payload':data}

class Wire:
    def __init__(self, host, port=10000):
        self.host, self.port = host, port
        self.sock = None
        self.buffer = bytearray()
    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=8)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (f'GET /index.html HTTP/1.1\r\nHost: {self.host}:{self.port}\r\n'
                   f'Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n'
                   'Sec-WebSocket-Version: 13\r\nOrigin: null\r\n\r\n')
        self.sock.sendall(request.encode())
        while b'\r\n\r\n' not in self.buffer:
            part = self.sock.recv(4096)
            if not part: raise ConnectionError('Camera closed the connection')
            self.buffer.extend(part)
            if len(self.buffer) > 65536: raise ValueError('Oversized HTTP response')
        head, rest = bytes(self.buffer).split(b'\r\n\r\n',1)
        self.buffer = bytearray(rest)
        lines = head.decode('latin1').split('\r\n')
        if len(lines[0].split()) < 2 or lines[0].split()[1] != '101':
            raise ConnectionError('Camera did not accept WebSocket connection')
        headers = dict((k.strip().lower(),v.strip()) for k,v in (l.split(':',1) for l in lines[1:] if ':' in l))
        expected = base64.b64encode(hashlib.sha1((key+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
        if headers.get('sec-websocket-accept') != expected: raise ConnectionError('Invalid WebSocket response')
    def exact(self, count):
        while len(self.buffer) < count:
            part = self.sock.recv(min(65536,count-len(self.buffer)))
            if not part: raise ConnectionError('Camera disconnected')
            self.buffer.extend(part)
        result = bytes(self.buffer[:count]); del self.buffer[:count]
        return result
    def send(self, payload, opcode=2):
        n=len(payload); mask=os.urandom(4)
        size=bytes([n|128]) if n<126 else b'\xfe'+struct.pack('!H',n) if n<65536 else b'\xff'+struct.pack('!Q',n)
        self.sock.sendall(bytes([128|opcode])+size+mask+bytes(v^mask[i%4] for i,v in enumerate(payload)))
    def receive(self):
        chunks=bytearray(); started=False
        while True:
            a,b=self.exact(2); opcode=a&15; n=b&127
            if a&112: raise ValueError('Unsupported WebSocket extension')
            if n==126:n=struct.unpack('!H',self.exact(2))[0]
            elif n==127:n=struct.unpack('!Q',self.exact(8))[0]
            if n>MAX_MESSAGE or len(chunks)+n>MAX_MESSAGE:raise ValueError('Camera frame too large')
            mask=self.exact(4) if b&128 else None
            data=self.exact(n)
            if mask:data=bytes(v^mask[i%4] for i,v in enumerate(data))
            if opcode==8:raise ConnectionError('Camera closed the stream')
            if opcode==9:self.send(data,10);continue
            if opcode==10:continue
            if opcode==2:
                if started:raise ValueError('Unexpected new WebSocket message')
                started=True
            elif opcode==0:
                if not started:raise ValueError('Unexpected continuation')
            else:raise ValueError('Unexpected WebSocket opcode')
            chunks.extend(data)
            if a&128:return bytes(chunks)
    def close(self):
        if self.sock:
            try:self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:pass
            self.sock.close()

class Camera:
    def __init__(self, host, port=10000):
        self.wire=Wire(host,port);self.sid=secrets.randbelow(9000)+1000;self.ticket=1;self.last_ping=0
        self.send_lock=threading.Lock();self.closed=threading.Event()
    def send(self,command,body):
        message=wrap(command,self.sid,body)
        with self.send_lock:
            self.wire.send(TRANSPORT+u32(len(message)));self.wire.send(message)
    def packet(self):
        while True:
            d=self.wire.receive()
            if d.startswith(TRANSPORT) or d==OPEN_OK:continue
            if len(d)<32 or d[:4]!=MAGIC:raise ValueError('Unknown camera packet')
            if int.from_bytes(d[28:32],'little')!=len(d)-32:raise ValueError('Incomplete camera packet')
            if int.from_bytes(d[4:8],'little')==17:
                self.send(18,d[32:])
                continue
            return d
    def wait(self, command, inner=False):
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            d=self.packet()
            if inner:
                if d[32:36]!=b'P2PK' or len(d)<56:continue
                current=int.from_bytes(d[44:48],'little'); result=int.from_bytes(d[48:52],'little',signed=True)
            else:
                current=int.from_bytes(d[4:8],'little');result=int.from_bytes(d[24:28],'little',signed=True)
            if current==command:
                if result:raise PermissionError(f'Camera rejected request {command} (code {result})')
                return d
        raise TimeoutError('Camera response timed out')
    def connect(self,username,password,channel=0,stream=1,password_format='plain'):
        self.wire.connect();self.wire.send(OPEN+u32(self.sid))
        if self.wire.receive()!=OPEN_OK:raise ConnectionError('Camera session was not accepted')
        self.send(20,u32(self.sid)+u32(2));self.wait(21)
        # The capture uses auth command 140, two 1024-byte fields, and a 32-character digest.
        # MD5(password) is an inferred credential transformation; live authentication remains to be verified.
        user=username.encode('utf8')
        if len(user)>1023:raise ValueError('Username is too long')
        if password_format == 'digest':
            if len(password)!=32 or any(c not in '0123456789abcdefABCDEF' for c in password):
                raise ValueError('Saved credential must contain 32 hexadecimal characters')
            digest=password.lower().encode('ascii')
        elif password_format == 'plain':
            digest=hashlib.md5(password.encode('utf8')).hexdigest().encode('ascii')
        else:
            raise ValueError('Unknown password format')
        auth=user+b'\0'+bytes(1023-len(user))+digest+b'\0'+bytes(991)
        self.send(43,api(140,self.ticket,auth));self.ticket+=1;self.wait(141,True)
        self.send(19,api(30,self.ticket,struct.pack('<III',channel,stream,2)));self.wait(31,True)
        self.last_ping=time.monotonic()
        threading.Thread(target=self.keep_alive,daemon=True).start()
    def keep_alive(self):
        while not self.closed.wait(3):
            try:self.send(17,bytes(96))
            except OSError:return
    def next_video(self):
        return video_packet(self.packet())
    def close(self):
        self.closed.set()
        with self.send_lock:self.wire.close()
