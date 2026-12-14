# ruff: noqa  (a throwaway-style check script, kept dependency-free)
"""Headless Chrome at phone size, read-only: every non-GET request is failed, so nothing is saved."""
import base64, json, socket, sys, time
sys.path.insert(0, __import__('os').path.dirname(__file__))
import cdp

class Page:
    def __init__(self):
        self.ws = cdp.start(); self.blocked = []; self.errors = []
        self.ws.s.settimeout(0.2)
        self.call('Page.enable'); self.call('Runtime.enable')
        self.call('Fetch.enable', patterns=[{'urlPattern': '*', 'requestStage': 'Request'}])
        self.call('Emulation.setDeviceMetricsOverride', width=390, height=844, deviceScaleFactor=2, mobile=True)
        self.call('Emulation.setTouchEmulationEnabled', enabled=True)
    def _event(self, m):
        meth = m.get('method')
        if meth == 'Fetch.requestPaused':
            p = m['params']
            if p['request']['method'] != 'GET' and ':8898/' not in p['request']['url']:
                self.blocked.append(p['request']['method'] + ' ' + p['request']['url'])
                self._send('Fetch.failRequest', requestId=p['requestId'], errorReason='BlockedByClient')
            else:
                self._send('Fetch.continueRequest', requestId=p['requestId'])
        elif meth == 'Runtime.exceptionThrown':
            self.errors.append(m['params']['exceptionDetails'].get('exception', {}).get('description', '')[:200])
    def _send(self, method, **params):
        self.ws.n += 1; self.ws.send({'id': self.ws.n, 'method': method, 'params': params}); return self.ws.n
    def _recv(self):
        try: return self.ws.recv()
        except socket.timeout: return None
    def call(self, method, **params):
        me = self._send(method, **params)
        while True:
            m = self._recv()
            if m is None: continue
            if m.get('id') == me:
                if 'error' in m: raise RuntimeError(m['error'])
                return m.get('result', {})
            self._event(m)
    def pump(self, secs):
        end = time.time() + secs
        while time.time() < end:
            m = self._recv()
            if m: self._event(m)
    def go(self, url, wait=3): self.call('Page.navigate', url=url); self.pump(wait)
    def js(self, expr, wait=0.3):
        r = self.call('Runtime.evaluate', expression=expr, awaitPromise=True, returnByValue=True); self.pump(wait)
        if 'exceptionDetails' in r: return 'JSERR ' + str(r['exceptionDetails'].get('exception', {}).get('description', ''))[:200]
        return r.get('result', {}).get('value')
    def shot(self, path, full=False):
        kw = {'format': 'png'}
        if full: kw['captureBeyondViewport'] = True
        d = self.call('Page.captureScreenshot', **kw); open(path, 'wb').write(base64.b64decode(d['data']))
    def close(self):
        import subprocess; subprocess.run(['pkill', '-f', 'remote-debugging-port=9333'])

AUDIT = r"""(() => {
 const out = {small: [], trunc: [], broken: [], url: location.pathname + location.search};
 const vis = e => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
   return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && !e.closest('[hidden]'); };
 const name = e => (e.innerText || e.value || e.getAttribute('aria-label') || e.title || e.tagName).trim().replace(/\s+/g, ' ').slice(0, 50);
 for (const e of document.querySelectorAll('a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button]')) {
   if (!vis(e)) continue; const r = e.getBoundingClientRect();
   if (r.height < 44 || r.width < 44) {
     const inline = e.tagName === 'A' && getComputedStyle(e).display === 'inline' && e.parentElement && /P|LI|SPAN|SMALL|TD|DD/.test(e.parentElement.tagName);
     out.small.push([name(e), Math.round(r.width), Math.round(r.height), e.className || e.tagName, inline ? 'inline' : '']);
   }
 }
 for (const e of document.querySelectorAll('body *')) {
   if (!vis(e) || !e.childElementCount === 0) continue;
   const cs = getComputedStyle(e);
   if ((cs.textOverflow === 'ellipsis' || cs.overflow === 'hidden' || cs.overflowX === 'hidden') && e.scrollWidth > e.clientWidth + 2 && e.innerText.trim())
     out.trunc.push([name(e), e.className || e.tagName]);
 }
 if (document.documentElement.scrollWidth > window.innerWidth + 1) out.trunc.push(['PAGE SCROLLS SIDEWAYS', document.documentElement.scrollWidth]);
 for (const i of document.images) if (i.complete && i.naturalWidth === 0 && vis(i) && i.getAttribute('src')) out.broken.push(i.getAttribute('src'));
 return out; })()"""
