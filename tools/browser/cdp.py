# ruff: noqa  (a throwaway-style check script, kept dependency-free)
"""Tiny Chrome DevTools client (no deps): headless phone-size screenshots of the app."""
import base64, json, os, socket, struct, subprocess, sys, time, urllib.request

class WS:
    def __init__(self, url):
        host, rest = url[5:].split('/', 1)
        h, p = host.split(':')
        self.s = socket.create_connection((h, int(p)))
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.send((f"GET /{rest} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                     f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b''
        while b'\r\n\r\n' not in buf: buf += self.s.recv(4096)
        self.buf = buf.split(b'\r\n\r\n', 1)[1]
        self.n = 0
    def send(self, obj):
        data = json.dumps(obj).encode(); mask = os.urandom(4)
        hdr = bytes([0x81])
        L = len(data)
        hdr += bytes([0x80 | L]) if L < 126 else (bytes([0x80 | 126]) + struct.pack('>H', L) if L < 65536 else bytes([0x80 | 127]) + struct.pack('>Q', L))
        self.s.send(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
    def _read(self, n):
        while len(self.buf) < n: self.buf += self.s.recv(1 << 20)
        out, self.buf = self.buf[:n], self.buf[n:]; return out
    def recv(self):
        msg = b''
        while True:
            b0, b1 = self._read(2)
            L = b1 & 0x7f
            if L == 126: L = struct.unpack('>H', self._read(2))[0]
            elif L == 127: L = struct.unpack('>Q', self._read(8))[0]
            msg += self._read(L)
            if b0 & 0x80: return json.loads(msg)
    def call(self, method, **params):
        self.n += 1; me = self.n
        self.send({'id': me, 'method': method, 'params': params})
        while True:
            m = self.recv()
            if m.get('id') == me:
                if 'error' in m: raise RuntimeError(m['error'])
                return m.get('result', {})
            if m.get('method') == 'Runtime.exceptionThrown': print('JS error:', m['params']['exceptionDetails'].get('exception', {}).get('description', '')[:300])

def start():
    d = __import__('tempfile').mkdtemp(prefix='cg-chrome-')
    subprocess.Popen(['google-chrome', '--headless=new', '--remote-debugging-port=9333', f'--user-data-dir={d}',
                      '--no-first-run', '--disable-gpu', 'about:blank'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            tabs = json.load(urllib.request.urlopen('http://127.0.0.1:9333/json'))
            page = next(t for t in tabs if t['type'] == 'page'); return WS(page['webSocketDebuggerUrl'])
        except Exception: time.sleep(0.2)
    raise SystemExit('no chrome')

if __name__ == '__main__':
    ws = start()
    ws.call('Page.enable'); ws.call('Runtime.enable'); ws.call('Fetch.enable', patterns=[{'urlPattern': '*/rate'}, {'urlPattern': '*/mark'}, {'urlPattern': '*/unknown'}])
    ws.call('Emulation.setDeviceMetricsOverride', width=390, height=844, deviceScaleFactor=2, mobile=True)
    ws.call('Emulation.setTouchEmulationEnabled', enabled=True)
    out = 'data/review/'
    def go(url, wait=3): ws.call('Page.navigate', url=url); time.sleep(wait)
    def js(expr, wait=0.5):
        r = ws.call('Runtime.evaluate', expression=expr, awaitPromise=True, returnByValue=True); time.sleep(wait); return r.get('result', {}).get('value')
    def shot(name):
        d = ws.call('Page.captureScreenshot', format='png'); open(out + name, 'wb').write(base64.b64decode(d['data'])); print('saved', name)
    for step in json.load(open(sys.argv[1])):
        if 'go' in step: go(step['go'], step.get('wait', 3))
        if 'js' in step: print(step.get('label', ''), js(step['js'], step.get('wait', 0.5)))
        if 'shot' in step: shot(step['shot'])
    subprocess.run(['pkill', '-f', 'remote-debugging-port=9333'])
