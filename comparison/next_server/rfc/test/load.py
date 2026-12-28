#!/usr/bin/env python3
"""Hostile and heavy clients, with an honest client beside them. usage: test/load.py [name...]"""
import os, resource, select, socket, subprocess, sys, time, threading
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from syntax import ROOT, start, G, parse
resource.setrlimit(resource.RLIMIT_NOFILE, (resource.getrlimit(resource.RLIMIT_NOFILE)[1],)*2)
MIB = 1 << 20
PORT = 0; PROC = None

def conn(rcv=0):
    s = socket.socket(); s.settimeout(40)
    if rcv: s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcv)
    s.connect(('127.0.0.1', PORT)); return s
def one(s, data):
    """One response on a kept connection."""
    s.sendall(data); return answer(s)
def answer(s):
    d = b''
    while b'\r\n\r\n' not in d:
        x = s.recv(65536)
        if not x: raise EOFError(d)
        d += x
    h, _, b = d.partition(b'\r\n\r\n')
    n = 0 if b' 100 ' in h[:13] else int(h.lower().split(b'content-length: ')[1].split(b'\r\n')[0])
    b = [b]; have = len(b[0])
    while have < n:
        x = s.recv(MIB)
        if not x: raise EOFError
        b.append(x); have += len(x)
    return int(h[9:12]), h, b''.join(b)
def up(n): return b'POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: %d\r\n\r\n' % n
def honest(big=True, chunked=False):
    """Milliseconds for a GET, a small echo and a 1 MiB echo on a new connection."""
    r = []
    for kind in ('get', 'small', 'big')[:3 if big else 2]:
        t = time.time(); s = conn()
        if kind == 'get': assert one(s, G)[2] == b'Hello World!'
        else:
            b = os.urandom(MIB if kind == 'big' else 1000)
            st, _, got = one(s, up(len(b)) + b)
            assert st == 200 and got == b, st
        s.close(); r.append(round((time.time() - t) * 1000))
    return r
def rss():
    pid = PROC.pid
    return [l.split()[1] for l in open('/proc/%d/status' % pid) if l.startswith('VmRSS')][0] + ' kB'
def send_nb(s, data):
    """Sends what the kernel takes within a short time."""
    s.settimeout(0.2); m = memoryview(data)
    try:
        while m: m = m[s.send(m):]
    except (socket.timeout, OSError): pass
    s.settimeout(40); return len(data) - len(m)

def t_expect():
    s = conn(); st, h, _ = one(s, up(3).replace(b'\r\n\r\n', b'\r\nExpect: 100-continue\r\n\r\n')); assert st == 100
    st, _, b = one(s, b'abc'); assert (st, b) == (200, b'abc')
    s = conn(); st, h, _ = one(s, up(3).replace(b'/echo', b'/no').replace(b'\r\n\r\n', b'\r\nExpect: 100-continue\r\n\r\n')); assert st == 404 and b'Connection: close' in h; assert s.recv(9) == b''
    s = conn(); st, h, _ = one(s, up(MIB+1).replace(b'\r\n\r\n', b'\r\nExpect: 100-continue\r\n\r\n')); assert st == 413
def t_early():
    """A refusal comes before the request is complete, and FIN follows at once."""
    for d in (b'GET  / HTTP/1.1\r\n', b'\x16\x03\x01', b'GET / HTTP/1.1\r\nHost : a\r\n', up(5).replace(b': 5', b': x')):
        t = time.time(); s = conn(); st, h, b = one(s, d); assert st == 400 and b == b''; assert s.recv(9) == b''; assert time.time() - t < 1
def t_too_large():
    """The answer survives an upload that does not stop."""
    for n in (MIB + 1, 40 * MIB):
        s = conn(); s.sendall(up(n) + b'x' * n); assert answer(s)[0] == 413; assert s.recv(9) == b''
    s = conn(); s.sendall(b'POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n' + (b'10000\r\n' + b'x' * 65536 + b'\r\n') * 40); assert answer(s)[0] == 413
def t_sizes():
    for n in (1, 16383, 16384, 16385, 49151, 49152, 49153, MIB - 1, MIB):
        b = os.urandom(n); s = conn()
        for k in (n, 1000, 7):
            if n // k > 20000: continue
            c = b''.join(b'%x\r\n%s\r\n' % (len(b[i:i+k]), b[i:i+k]) for i in range(0, n, k)) + b'0\r\nX-Note: end\r\n\r\n'
            for msg in (up(n) + b, b'POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n' + c):
                threading.Thread(target=s.sendall, args=(msg + G,)).start()
                buf = b''; f = s
                want = None
                while want is None or len(buf) < want:
                    x = f.recv(MIB); assert x; buf += x
                    if want is None and b'\r\n\r\n' in buf:
                        i = buf.index(b'\r\n\r\n') + 4; assert b'Content-Length: %d\r' % n in buf[:i]; want = i + n + 1
                assert buf[i:i+n] == b, n
                while not buf.endswith(b'Hello World!'): x = f.recv(99999); assert x; buf += x
                rs = parse(buf, ()); assert len(rs) == 2 and len(rs[0][1]) == (5 if b'chunked' in msg[:80] else 4) - 1, rs[0][1]
def t_quiet():
    q = [conn() for _ in range(3000)]; print('  honest beside 3000 quiet', honest(), rss())
    assert all(one(s, G)[0] == 200 for s in q)
def t_descriptors():
    """Out of file descriptors: the server gives some back and goes on."""
    global PORT
    k = socket.socket(); k.bind(('127.0.0.1', 0)); port = k.getsockname()[1]; k.close()
    p = subprocess.Popen(['sh', '-c', 'ulimit -n 100; exec "$0" "$1"', os.path.join(ROOT, 'server'), str(port)], stderr=subprocess.DEVNULL)
    time.sleep(1.5); old, PORT = PORT, port
    try:
        q = [conn() for _ in range(300)]; time.sleep(1.5); print('  honest', honest()); assert p.poll() is None
    finally: p.kill(); PORT = old
def t_flood():
    """More connections than the limit: new ones still get in."""
    q = []
    for i in range(12000):
        q.append(conn())
        if i % 1000 == 0: one(conn(), G)
    print('  honest after 12000 quiet', honest(), rss())
def t_stalled_uploads(count=700, less=1):
    q = []
    b = up(MIB) + b'x' * (MIB - less)
    t = time.time()
    with ThreadPoolExecutor(32) as ex:
        def f(_): s = conn(); send_nb(s, b); return s
        q = ex.submit(lambda: 0) and list(ex.map(f, range(count)))
    print('  %d stalled uploads sent in %.1fs' % (count, time.time() - t))
    for _ in range(5): print('  honest', honest(), rss()); time.sleep(1)
def t_stalled_3000():
    t_stalled_uploads(3000)
def t_unread_echo():
    """Whole uploads whose echo nobody reads."""
    t_stalled_uploads(700, 0)
def t_stalled_heads():
    q = []
    for _ in range(5000): s = conn(); s.sendall(b'GET / HTTP/1.1\r\nHost: a\r\nX: ' + b'a' * 31000); q.append(s)
    print('  honest beside 5000 stalled heads', honest(), rss())
def t_pipeline_unread():
    q = []
    for _ in range(300): s = conn(4096); send_nb(s, G * 60000); q.append(s)
    print('  honest beside 300 that never read', honest(), rss())
def t_many_uploads():
    """Honest load beyond memory: every upload must finish."""
    n = 600; b = os.urandom(MIB); t = time.time(); done = 0
    st = {}; ep = select.epoll(); m = memoryview(up(MIB) + b)
    for _ in range(n): s = conn(); s.setblocking(False); st[s.fileno()] = [s, 0, bytearray()]; ep.register(s, select.EPOLLIN | select.EPOLLOUT)
    while st:
        ev = ep.poll(40); assert ev, 'stuck with %d left' % len(st)
        for fd, e in ev:
            c = st[fd]
            if e & select.EPOLLOUT and c[1] < len(m):
                try: c[1] += c[0].send(m[c[1]:c[1] + 65536])
                except BlockingIOError: pass
                if c[1] == len(m): ep.modify(fd, select.EPOLLIN)
            if e & select.EPOLLIN:
                x = c[0].recv(MIB); assert x, ('closed early', bytes(c[2][:80])); c[2] += x
                assert c[2][9:12] == b'200', bytes(c[2][:100])
                if len(c[2]) >= MIB:
                    i = c[2].index(b'\r\n\r\n') + 4
                    if len(c[2]) == i + MIB: assert c[2][i:] == b; done += 1; ep.unregister(fd); c[0].close(); del st[fd]
    print('  %d MiB echoes at once in %.1fs' % (done, time.time() - t), rss())
def t_timeouts():
    a = conn(); a.sendall(b'GET / HT'); b = conn(); b.sendall(up(10) + b'x'); c = conn(); t = time.time()
    trick = conn(); trick.sendall(b'GET / HTTP/1.1\r\n'); end = []
    def drip():
        try:
            while 1: trick.sendall(b'a'); time.sleep(.5)
        except OSError: end.append(time.time() - t)
    th = threading.Thread(target=drip); th.start()
    for s in (a, b): assert answer(s)[0] == 408; print('  408 after %.1fs' % (time.time() - t))
    th.join(40); assert end; print('  dripping client cut after %.1fs' % end[0]); assert one(c, G)[0] == 200
def t_churn():
    """Resets and abandoned requests at every point."""
    import struct, random
    r = random.Random(2); m = up(200000) + b'x' * 200000
    for i in range(3000):
        s = conn(); s.settimeout(.001)
        try: s.send(m[:r.choice((0, 5, 60, 5000, 200100))]); r.random() < .3 and s.recv(100)
        except OSError: pass
        if i % 2: s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        s.close()
    print('  honest', honest(), rss())
def t_rate():
    s = conn(); n = 100; t = time.time(); k = 0
    while time.time() - t < 3:
        s.sendall(G * n); k += n; d = b''
        while d.count(b'Hello World!') < n: d += s.recv(99999)
    print('  pipelined GETs per second on one connection: %d' % (k / 3))

names = sys.argv[1:] or [n[2:] for n in list(globals()) if n.startswith('t_')]
fail = 0
for n in names:
    PROC, PORT = start()
    print(n)
    try: globals()['t_' + n](); assert PROC.poll() is None; honest()
    except Exception as e:
        import traceback; fail += 1; print('FAIL', n, repr(e)[:300]); traceback.print_exc(limit=-3)
    PROC.kill(); PROC.wait()
print('failures:', fail); sys.exit(fail > 0)
