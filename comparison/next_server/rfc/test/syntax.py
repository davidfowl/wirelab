#!/usr/bin/env python3
"""Exact-behaviour tests. usage: test/syntax.py [PORT]  (starts ./server itself without PORT)"""
import os, socket, subprocess, sys, time, re, random
from concurrent.futures import ThreadPoolExecutor
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def start():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
    p = subprocess.Popen([ROOT + '/server', str(port)], stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', port)).close(); return p, port
        except OSError: time.sleep(.05)
    raise SystemExit('no start')

def parse(data, heads):
    """[(status, fields, body)], strict. heads says which responses have no content."""
    out = []; i = 0
    while data:
        head, sep, rest = data.partition(b'\r\n\r\n')
        assert sep, ('truncated head', data[:80])
        lines = head.decode('latin1').split('\r\n')
        m = re.fullmatch(r'HTTP/1\.1 (\d{3}) [ -~]+', lines[0]); assert m, lines[0]
        st = int(m[1]); f = {}
        for l in lines[1:]:
            n, v = l.split(': ', 1); assert n.lower() not in f, l; f[n.lower()] = v
        if st == 100: assert not f; out.append((100, f, b'')); data = rest; continue
        assert re.fullmatch(r'\w{3}, \d\d \w{3} \d{4} \d\d:\d\d:\d\d GMT', f['date'])
        n = 0 if i in heads and st < 400 or i in heads and st == 404 else int(f['content-length'])
        assert len(rest) >= n, 'short body'
        out.append((st, f, rest[:n])); data = rest[n:]; i += 1
    return out

def talk(port, pieces, heads=(), half=True, delay=0.0):
    """Sends pieces, half-closes if asked, reads to EOF."""
    s = socket.create_connection(('127.0.0.1', port)); s.settimeout(10)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    for p in pieces:
        s.sendall(p)
        if delay: time.sleep(delay)
    if half: s.shutdown(socket.SHUT_WR)
    d = b''
    while True:
        x = s.recv(65536)
        if not x: break
        d += x
    s.close()
    return parse(d, heads)

H = b'Host: a\r\n'
G = b'GET / HTTP/1.1\r\nHost: a\r\n\r\n'
def g(t=b'/', m=b'GET', v=b'HTTP/1.1', h=H, b=b''): return m+b' '+t+b' '+v+b'\r\n'+h+b'\r\n'+b
def e(h, b=b''): return g(b'/echo', b'POST', h=H+h, b=b)
def ch(b, h=b''): return e(b'Transfer-Encoding: chunked\r\n'+h, b)
OK, NF, BAD = 'ok', 'nf', 400
C = []  # (name, bytes, expected list); every case is followed by a valid GET, which must be answered unless closed
def c(name, data, *exp, heads=()): C.append((name, data, list(exp), heads))
def echo(b, note=False): return ('echo', b, note)

c('get', g(), OK)
c('head', g(m=b'HEAD'), 'head', heads=(0,))
c('head 404', g(b'/x', b'HEAD'), 'head404', heads=(0,))
c('query', g(b'/?a=b/?'), OK); c('pct', g(b'/%41%zz'), BAD); c('pct ok', g(b'/%41'), NF); c('pct short', g(b'/%4'), BAD)
for t in (b'/#f', b'/a"b', b'/a\\b', b'/<', b'/\x80', b'/?\xff', b'echo', b'*', b'a:80', b'http:/x', b'http://', b'http:///x', b'http://u@a/', b'http://a:b/', b'http://a:99999/', b'://a/', b'1http://a/', b'http://a/#x', b'http://[::1/'):
    c('target %r' % t, g(t), BAD)
for t in (b'http://a', b'http://a/', b'HTTP://a:80/', b'http://a:/', b'http://a?x', b'http://[::1]:80/', b'http://a%20b/'): c('target %r' % t, g(t), OK)
c('foreign', g(b'ftp://a/'), NF); c('https', g(b'https://a/'), 421); c('dslash', g(b'//'), NF)
c('options *', g(b'*', b'OPTIONS'), NF); c('options abs', g(b'http://a', b'OPTIONS'), NF)
c('connect', g(b'a:80', b'CONNECT'), 'nfclose')
for t in (b'a', b'a:', b'a:0', b'a:x', b'/', b':80', b'http://a:80', b'a:65536'): c('connect %r' % t, g(t, b'CONNECT'), BAD)
c('method', g(m=b'FOO'), NF); c('lower', g(m=b'get'), NF); c('post /', g(m=b'POST'), NF); c('get echo', g(b'/echo'), NF)
c('m token', g(m=b'G(T'), BAD); c('m empty', b' / HTTP/1.1\r\n'+H+b'\r\n', BAD)
for l in (b'GET  / HTTP/1.1', b'GET /  HTTP/1.1', b'GET / HTTP/1.1 ', b'GET\t/ HTTP/1.1', b' GET / HTTP/1.1', b'GET /', b'GET / ', b'GET', b'GET / a HTTP/1.1', b'GET / http/1.1', b'GET / HTTP/1', b'GET / HTTP/1.10', b'GET / HTTP/11.1', b'GET / HTTP/+1.1', b'GET / HTTP/1,1', b'GET / HTTPS/1.1', b'GET /\x00 HTTP/1.1', b'GET /\r HTTP/1.1', b'\rGET / HTTP/1.1', b'\nGET / HTTP/1.1', b'GET /\x0bHTTP/1.1'):
    c('line %r' % l, l+b'\r\n'+H+b'\r\n', BAD)
c('2.0', g(v=b'HTTP/2.0'), 505); c('preface', b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n', 505); c('0.9', g(v=b'HTTP/0.9'), 505); c('1.2', g(v=b'HTTP/1.2'), OK)
c('tls', bytes([22,3,1,2,0,1,0,1,252,3,3]), BAD)
c('crlf first', b'\r\n\r\n'+g(), OK); c('many crlf', b'\r\n'*17+g(), BAD)
c('bare lf line', b'GET / HTTP/1.1\n'+H+b'\r\n', BAD); c('bare lf field', b'GET / HTTP/1.1\r\nHost: a\n\r\n', BAD); c('bare lf end', b'GET / HTTP/1.1\r\nHost: a\r\n\n', BAD)
c('no host', g(h=b''), BAD); c('two hosts', g(h=H+H), BAD); c('empty host', g(h=b'Host:\r\n'), OK); c('two empty hosts', g(h=b'Host:\r\nHost:\r\n'), BAD)
for h in (b'a b', b'a,b c', b'a/b', b'u@a', b'a:b', b':80', b'a:80:80', b'[::1', b'[::1]x', b'[1::2::3]', b'[1:2:3]', b'[g::]', b'[::1.2.3.256]', b'a%2', b'\xe9', b'http://a', b'[1:2:3:4:5:6:7::8]', b'a?', b'[]', b'[:::]', b'[1:]'): c('host %r' % h, g(h=b'Host: '+h+b'\r\n'), BAD)
for h in (b'a:', b'a:80', b'[::1]:8', b'[::]', b'[1:2:3:4:5:6:7:8]', b'[1:2:3:4:5:6:1.2.3.4]', b'[::ffff:1.2.3.4]', b'[v1.a:b]', b'1.2.3.4', b'a_b', b'a%41', b'\t a \t'): c('host %r' % h, g(h=b'Host: '+h+b'\r\n'), OK)
for l in (b'X : a', b' X: a', b'\tX: a', b'X', b': a', b'X\x00: a', b'X: a\x00b', b'X: a\x01', b'X: \x7f', b'X: a\rb', b'X: a\r', b'X(: a', b'X\xe9: a', b'X: a\r\n b', b'X: a\r\n\tb', b'X y: a'):
    c('field %r' % l, g(h=H+l+b'\r\n'), BAD); c('trailer %r' % l, ch(b'0\r\n'+l+b'\r\n\r\n'), BAD)
c('ws first field', g(h=b' '+H), BAD)
for l in (b'X:', b'X:a', b'X: \xff\x80', b'X: a\tb', b'!#$%&\'*+-.^_`|~: 1', b'X:  \t a:b  \t', b'X: "'): c('field %r' % l, g(h=H+l+b'\r\n'), OK)
c('host case', g(h=b'hOsT: a\r\n'), OK)
# lengths
c('cl', e(b'Content-Length: 3\r\n', b'abc'), echo(b'abc')); c('cl 0', e(b'Content-Length: 0\r\n'), echo(b'')); c('cl none', e(b''), echo(b''))
c('cl 003', e(b'Content-Length: 003\r\n', b'abc'), echo(b'abc'))
c('cl list', e(b'Content-Length: 3, 3\r\n', b'abc'), echo(b'abc')); c('cl twice', e(b'Content-Length: 3\r\n'*2, b'abc'), echo(b'abc'))
for v in (b'', b'+3', b'-3', b'0x3', b'3 3', b'3;', b'3,4', b'3,', b',3', b'a', b'3.0', b'\xb2', b'3\r\nContent-Length: 4', b'"3"', b'3_0'): c('cl %r' % v, e(b'Content-Length: '+v+b'\r\n', b'abc'), BAD)
for v in (b'1048577', b'9223372036854775808', b'18446744073709551619', b'9'*400): c('cl %r' % v[:20], e(b'Content-Length: '+v+b'\r\n', b'abc'), 413)
c('cl short', e(b'Content-Length: 300\r\n', b'abc'), 'short')
c('get body', g(h=H+b'Content-Length: 27\r\n', b=G), OK); c('404 body', g(b'/x', b'PUT', h=H+b'Content-Length: 27\r\n', b=G), NF)
c('get chunked', g(h=H+b'Transfer-Encoding: chunked\r\n', b=b'1b\r\n'+G+b'\r\n0\r\n\r\n'), OK)
# transfer codings
for v in (b'Chunked', b'chunked,', b', ,chunked', b' chunked\t', ): c('te %r' % v, e(b'Transfer-Encoding: '+v+b'\r\n', b'0\r\n\r\n'), echo(b''))
for v in (b'', b'gzip', b'chunked, gzip', b'chunked, chunked', b'chunked;a=b', b'xchunked', b'chunked chunked', b'"chunked"', b'identity', b'chun\x0bked', b'chunked\r\nTransfer-Encoding: chunked', b'chunked\r\nTransfer-Encoding: identity', b'chunked;'): c('te %r' % v, e(b'Transfer-Encoding: '+v+b'\r\n', b'0\r\n\r\n'), BAD)
c('te gzip chunked', e(b'Transfer-Encoding: gzip, chunked\r\n', b'0\r\n\r\n'), 501)
c('te cl', ch(b'0\r\n\r\n', b'Content-Length: 5\r\n'), BAD); c('cl te', e(b'Content-Length: 5\r\nTransfer-Encoding: chunked\r\n', b'0\r\n\r\n'), BAD)
c('te 1.0', g(b'/echo', b'POST', b'HTTP/1.0', H+b'Transfer-Encoding: chunked\r\nConnection: keep-alive\r\n', b'0\r\n\r\n'), BAD)
# chunks
for b, x in ((b'3\r\nabc\r\n0\r\n\r\n', b'abc'), (b'A\r\n0123456789\r\n0\r\n\r\n', b'0123456789'), (b'a\r\n0123456789\r\n1\r\nx\r\n000\r\n\r\n', b'0123456789x'), (b'0'*40+b'3\r\nabc\r\n0\r\n\r\n', b'abc'),
    (b'3;a\r\nabc\r\n0\r\n\r\n', b'abc'), (b'3 ; a = b ;c="x;\\"\\\\\t\xff"\t;d\r\nabc\r\n0;z=1\r\n\r\n', b'abc')):
    c('chunk %r' % b[:30], ch(b), echo(x))
for b in (b'\r\nabc', b'g\r\n', b'3\nabc\r\n0\r\n\r\n', b'3\r\nabc\n0\r\n\r\n', b'3\r\nabc0\r\n\r\n', b'3\r\nabcd\r\n0\r\n\r\n', b'3 \r\nabc\r\n0\r\n\r\n', b' 3\r\nabc\r\n0\r\n\r\n', b'0x3\r\nabc\r\n0\r\n\r\n', b'+3\r\nabc\r\n0\r\n\r\n', b'-1\r\n', b'3;\r\nabc\r\n0\r\n\r\n', b'3;a=\r\nabc\r\n0\r\n\r\n',
    b'3;a \r\nabc\r\n0\r\n\r\n', b'3;=b\r\nabc\r\n0\r\n\r\n', b'3;a="b\r\nabc\r\n0\r\n\r\n', b'3;a=b c\r\nabc\r\n0\r\n\r\n', b'3;a\nb\r\nabc\r\n0\r\n\r\n', b'3;a="\n"\r\nabc\r\n0\r\n\r\n', b'3;a="\\\n"\r\nabc\r\n0\r\n\r\n', b'3\rx\nabc\r\n0\r\n\r\n', b'0\n\r\n', b'0\r\n\n', b'0\r\nX-Note: end\n\r\n', b'3 3\r\nabc\r\n0\r\n\r\n', b'3,\r\nabc', b'3;a\x00\r\nabc\r\n0\r\n\r\n', b'3;a="b"c\r\nabc\r\n0\r\n\r\n'):
    c('chunk %r' % b, ch(b), BAD)
for b in (b'100001\r\n', b'ffffffffffffffff\r\n', b'10000000000000003\r\nabc\r\n0\r\n\r\n', b'80000000\r\n', b'100000003\r\nabc'): c('chunk %r' % b, ch(b), 413)
for b in (b'5\r\nabc', b'3\r\nabc', b'3\r\nabc\r\n', b'3\r\nabc\r\n0', b'3\r\nabc\r\n0\r\n', b'3\r\nabc\r\n0\r\nX: y\r\n', b''): c('chunk end %r' % b, ch(b), 'short')
c('ext flood', ch((b'1;'+b'a'*2000+b'\r\nx\r\n')*40+b'0\r\n\r\n'), BAD)
c('trailer flood', ch(b'0\r\n'+b'X: '+b'a'*20000+b'\r\n\r\n'), 431); c('trailer many', ch(b'0\r\n'+b'X: aaaaaaa\r\n'*3000+b'\r\n'), 431)
for l, y in ((b'X-Note: end', 1), (b'x-nOTE:\t end \t', 1), (b'X-Note: End', 0), (b'X-Note: ends', 0), (b'X-Note:', 0), (b'X-Notes: end', 0), (b'A: b\r\nX-Note: end\r\nContent-Length: 9\r\nHost: b', 1)):
    c('note %r' % l, ch(b'1\r\nz\r\n0\r\n'+l+b'\r\n\r\n'), echo(b'z', y))
c('note header', ch(b'0\r\n\r\n', b'X-Note: end\r\n'), echo(b'')); c('note not kept', ch(b'0\r\nX-Note: end\r\n\r\n')+ch(b'0\r\n\r\n'), echo(b'', 1), echo(b''))
# persistence
c('close', g(h=H+b'Connection: close\r\n'), 'okclose'); c('close list', g(h=H+b'Connection: x, CLOSE\r\n'), 'okclose'); c('close 2', g(h=H+b'Connection: keep-alive\r\nConnection: close\r\n'), 'okclose')
c('close echo', e(b'Connection: close\r\nContent-Length: 1\r\n', b'q'), 'echoclose')
c('keep', g(h=H+b'Connection: keep-alive\r\n'), OK); c('closed', g(h=H+b'Connection: closed\r\n'), OK)
c('1.0', g(v=b'HTTP/1.0', h=b''), 'okclose'); c('1.0 ka', g(v=b'HTTP/1.0', h=b'Connection: Keep-Alive\r\n'), OK); c('1.0 two hosts', g(v=b'HTTP/1.0', h=H+H), BAD); c('1.0 post', g(b'/echo', b'POST', b'HTTP/1.0', b'Content-Length: 2\r\n', b'hi'), 'echoclose')
c('upgrade', g(h=H+b'Connection: upgrade, HTTP2-Settings\r\nUpgrade: h2c\r\nHTTP2-Settings: AA\r\n'), OK)
c('pipeline', G*50+e(b'Content-Length: 1\r\n', b'x')+g(b'/n')+G, *[OK]*50, echo(b'x'), NF, OK)
c('pipeline bad', G+g(h=b'')+G, OK, BAD)
c('expect other', e(b'Expect: x\r\nContent-Length: 1\r\n', b'a'), 417); c('expect none', g(h=H+b'Expect: 100-continue\r\n'), OK); c('expect with body', e(b'Expect: 100-Continue\r\nContent-Length: 1\r\n', b'a'), 'maybe100', echo(b'a'))
c('expect 1.0', g(b'/echo', b'POST', b'HTTP/1.0', b'Expect: 100-continue\r\nConnection: keep-alive\r\nContent-Length: 1\r\n', b'a'), echo(b'a'))
# limits
c('long target', g(b'/'+b'a'*8000), NF); c('414', g(b'/'+b'a'*20000), 414); c('414 big', g(b'/'+b'a'*300000), 414); c('long method', g(m=b'A'*20000), 501)
c('large field', g(h=H+b'X: '+b'a'*30000+b'\r\n'), OK); c('431', g(h=H+b'X: '+b'a'*33000+b'\r\n'), 431); c('431 many', g(h=H+b'X: a\r\n'*9000), 431); c('fields', g(h=H+b'X: a\r\n'*2000), OK)
c('exact head end', g(h=H+b'X: '+b'a'*(32768-9-5)+b'\r\n'), OK)

CLOSERS = {'nfclose': (404, b'Not found'), 'okclose': (200, b'Hello World!')}
def check(port, name, data, exp, heads, pieces, half=True):
    exp = list(exp)
    rs = talk(port, pieces, heads, half)
    if exp[0] == 'maybe100':
        exp.pop(0)
        if rs and rs[0][0] == 100: rs.pop(0)
    closes = False
    for x in exp:
        assert rs, 'missing response %r' % (x,)
        st, f, b = rs.pop(0); want_close = False
        if x == OK: assert (st, b) == (200, b'Hello World!')
        elif x == NF: assert (st, b) == (404, b'Not found'), (st, b)
        elif x == 'head': assert st == 200 and f['content-length'] == '12'
        elif x == 'head404': assert st == 404 and f['content-length'] == '9'
        elif x in CLOSERS: assert (st, b) == CLOSERS[x], (st, b); want_close = True
        elif x == 'echoclose': assert st == 200; want_close = True
        elif x == 'short': assert (st, b) == (400, b''), (st, b); want_close = True
        elif isinstance(x, tuple):
            assert (st, b) == (200, x[1]), (st, b[:50]); assert f.get('x-observed-note') == ('yes' if x[2] else None), f
        else:
            assert (st, b) == (x, b''), (st, b[:50]); want_close = x != 421
        assert (f.get('connection') == 'close') == want_close, f
        closes = want_close
    if not closes:
        assert half and rs and rs.pop(0)[0] == 200, 'follow-up not answered'
    assert not rs, ('extra responses', rs)

if __name__ == '__main__':
    proc = None
    if len(sys.argv) > 1: port = int(sys.argv[1])
    else: proc, port = start()
    bad = n = 0
    rnd = random.Random(1)
    def variants(c):
        name, data, exp, heads = c
        full = data if exp == ['short'] else data + G
        yield 'whole', [full]
        if len(full) < 3000: yield 'bytes', [full[i:i+1] for i in range(len(full))]
        cuts = sorted(rnd.randrange(len(full)) for _ in range(3)); yield 'cuts', [full[a:b] for a, b in zip([0]+cuts, cuts+[len(full)])]
    try:
        jobs = [(c, v, p) for c in C for v, p in variants(c)]
        def run(j):
            (name, data, exp, heads), v, p = j
            try: check(port, name, data, exp, heads, p); return None
            except Exception as ex: return '%s [%s]: %s %s' % (name, v, type(ex).__name__, str(ex)[:300])
        with ThreadPoolExecutor(8) as ex:
            for r in ex.map(run, jobs):
                n += 1
                if r: bad += 1; print('FAIL', r)
    finally:
        if proc: proc.kill()
    print('%d cases, %d runs, %d failures' % (len(C), n, bad)); sys.exit(bad > 0)
