"""Rebuild cases.json from the pinned nginx-tests tree. Reads files only.

    git submodule update --init --depth 1 -- comparison/sources/nginx-tests
    python comparison/replay/nginx/extract.py

The requests are written out here by hand, following each test's Perl. For
every case the script then checks that the test's name and its quoted Perl
argument are in the cited lines, and stops if one is not. Pass another path
to an nginx-tests tree as the argument.
"""
import base64
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "comparison/sources/nginx-tests"
PIN = "a4a6bbd1163ea0dc833ef5d22dcbe635c505833b"
if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=SRC, text=True).strip() != PIN:
    raise SystemExit(f"{SRC} is not at {PIN}")
BASE = f"https://github.com/nginx/nginx-tests/blob/{PIN}/"
CRLF = "\r\n"
cases = []
_lines = {}


def lines(f):
    if f not in _lines:
        _lines[f] = (SRC / f).read_text(encoding="latin-1").split("\n")
    return _lines[f]


def link(f, a, b=None):
    b = b or a
    assert 1 <= a <= b <= len(lines(f)), (f, a, b)
    return BASE + f + (f"#L{a}" if a == b else f"#L{a}-L{b}")


def endings(b):
    c, l = b.count(b"\r\n"), len(re.findall(rb"(?<!\r)\n", b))
    if c and l:
        return "mixed"
    if l:
        return "lf"
    if c:
        return "crlf"
    return "none"


def put(d, key, b):
    if all(x < 0x80 for x in b):
        d[key] = b.decode("ascii")
    else:
        d[key + "Base64"] = base64.b64encode(b).decode()


def case(f, a, b, desc, req, kind, nginx, version, adapted=None, helper=None,
         crlf=None, name=None, needle=None):
    """req/adapted are str (latin-1 = bytes); desc must appear in cited lines."""
    text = "\n".join(lines(f)[a - 1:b])
    nd = desc if needle is None else needle
    assert nd in text, (f, a, b, nd)
    rb = req.encode("latin-1")
    d = {"name": name or f"{f}: {desc}", "source": link(f, a, b)}
    if helper:
        d["helper"] = link(f, *helper)
    put(d, "request", rb)
    d["version"] = version
    le = endings(rb)
    d["lineEndings"] = le
    if crlf is None:
        crlf = le == "lf"
    if crlf:
        put(d, "requestCrlf", re.sub(rb"(?<!\r)\n", b"\r\n", rb))
    if adapted is not None:
        ab = adapted.encode("latin-1")
        d["path_neutral"] = True
        put(d, "requestAdapted", ab)
        if crlf:
            put(d, "requestAdaptedCrlf", re.sub(rb"(?<!\r)\n", b"\r\n", ab))
    d["nginx"] = nginx
    d["kind"] = kind
    cases.append(d)


def N(note, **kw):
    d = dict(kw)
    d["note"] = note
    return d


def http_get(url):
    return f"GET {url} HTTP/1.0\nHost: localhost\n\n"


# ================================================================ http_host.t
F = "http_host.t"
HH = (269, 277)   # http_host_header
HA = (279, 287)   # http_absolute_path


def hh(h):
    return f"GET / HTTP/1.0\nHost: {h}\n\n"


def ha(h):
    return f"GET http://{h}/ HTTP/1.0\nHost: localhost\n\n"


FUT = "[v0123456789aBcDeF.!$&'()*+,;=-._~AbCdEfGhIjKlMnOpQrStUvWxYz0123456789:]"
host_rows = [
 # (a, b, fn, host, desc, expect, since)
 (57, 58, 'h', '', 'domain empty (host header)', 400, None),
 (59, 60, 'a', '', 'domain empty (absolute request)', 400, None),
 (62, 63, 'h', 'l', 'domain single (host header)', 'l', None),
 (64, 65, 'a', 'l', 'domain single (absolute request)', 'l', None),
 (67, 68, 'h', 'L', 'domain single upper (host header)', 'l', None),
 (69, 70, 'a', 'L', 'domain single upper (absolute request)', 'l', None),
 (73, 74, 'h', 'abcd-ef.g02.xyz:', 'domain stray colon (host header)', 'abcd-ef.g02.xyz', None),
 (75, 76, 'a', 'abcd-ef.g02.xyz:', 'domain stray colon (absolute request)', 'abcd-ef.g02.xyz', None),
 (78, 79, 'h', '123.40.56.78:', 'ipv4 stray colon (host header)', '123.40.56.78', None),
 (80, 81, 'a', '123.49.0.78:', 'ipv4 stray colon (absolute request)', '123.49.0.78', None),
 (84, 85, 'h', 'www.abcd-ef.g02.xyz', 'domain w/o port (host header)', 'www.abcd-ef.g02.xyz', None),
 (86, 87, 'h', 'abcd-ef.g02.xyz:8080', 'domain w/port (host header)', 'abcd-ef.g02.xyz', None),
 (89, 90, 'a', 'abcd-ef.g02.xyz', 'domain w/o port (absolute request)', 'abcd-ef.g02.xyz', None),
 (91, 92, 'a', 'www.abcd-ef.g02.xyz:10', 'domain w/port (absolute request)', 'www.abcd-ef.g02.xyz', None),
 (95, 96, 'h', 'www.abcd-ef.g02.xyz.', 'domain w/ ending dot w/o port (host header)', 'www.abcd-ef.g02.xyz', None),
 (97, 98, 'h', 'abcd-ef.g02.xyz.:88', 'domain w/ ending dot w/port (host header)', 'abcd-ef.g02.xyz', None),
 (100, 101, 'a', 'www.abcd-ef.g02.xyz.', 'domain w/ ending dot w/o port (absolute request)', 'www.abcd-ef.g02.xyz', None),
 (102, 103, 'a', 'abcd-ef.g02.xyz.:2', 'domain w/ ending dot w/port (absolute request)', 'abcd-ef.g02.xyz', None),
 (108, 109, 'h', 'example.com.:1.2', 'domain w/ ending dot w/port dot (host header)', 400, '1.29.4'),
 (113, 114, 'h', '.', 'empty domain w/ ending dot (host header)', 400, None),
 (116, 117, 'a', 'example.com.:1.2', 'domain w/ ending dot w/port dot (absolute request)', 400, None),
 (118, 119, 'a', '.', 'empty domain w/ ending dot (absolute request)', 400, None),
 (122, 123, 'a', 'AbC-d93.0.34ZhGt-s.nk.Ru', 'mixed case domain w/o port (absolute request)', 'abc-d93.0.34zhgt-s.nk.ru', None),
 (124, 125, 'h', 'AbC-d93.0.34ZhGt-s.nk.Ru:88', 'mixed case domain w/port (host header)', 'abc-d93.0.34zhgt-s.nk.ru', None),
 (128, 129, 'h', '123.40.56.78', 'ipv4 w/o port (host header)', '123.40.56.78', None),
 (130, 131, 'h', '123.49.0.78:987', 'ipv4 w/port (host header)', '123.49.0.78', None),
 (136, 137, 'h', '123.49.0.78:98777', 'ipv4 w/port long (host header)', 400, '1.29.4'),
 (138, 139, 'h', '123.40.56.78:9000:80', 'ipv4 w/port double (host header)', 400, '1.29.4'),
 (143, 144, 'a', '123.49.0.78', 'ipv4 w/o port (absolute request)', '123.49.0.78', None),
 (145, 146, 'a', '123.40.56.78:123', 'ipv4 w/port (absolute request)', '123.40.56.78', None),
 (151, 152, 'a', '123.40.56.78:123456', 'ipv4 w/port long (absolute request)', 400, '1.29.3'),
 (156, 157, 'a', '123.40.56.78:9000:80', 'ipv4 w/port double (absolute request)', 400, None),
 (159, 160, 'h', '[abcd::ef98:0:7654:321]', 'ipv6 literal w/o port (host header)', '[abcd::ef98:0:7654:321]', None),
 (161, 162, 'h', '[abcd::ef98:0:7654:321]:80', 'ipv6 literal w/port (host header)', '[abcd::ef98:0:7654:321]', None),
 (164, 165, 'a', '[abcd::ef98:0:7654:321]', 'ipv6 literal w/o port (absolute request)', '[abcd::ef98:0:7654:321]', None),
 (166, 167, 'a', '[abcd::ef98:0:7654:321]:5', 'ipv6 literal w/port (absolute request)', '[abcd::ef98:0:7654:321]', None),
 (169, 170, 'h', '[::ffff:12.30.67.89]', 'ipv4-mapped ipv6 w/o port (host header)', '[::ffff:12.30.67.89]', None),
 (171, 172, 'h', '[::123.45.67.89]:4321', 'ipv4-mapped ipv6 w/port (host header)', '[::123.45.67.89]', None),
 (174, 175, 'a', '[::123.45.67.89]', 'ipv4-mapped ipv6 w/o port (absolute request)', '[::123.45.67.89]', None),
 (176, 177, 'a', '[::ffff:12.30.67.89]:4321', 'ipv4-mapped ipv6 w/port (absolute request)', '[::ffff:12.30.67.89]', None),
 (179, 180, 'h', 'example.com/\\:552', 'domain w/ path separators (host header)', 400, None),
 (181, 182, 'a', '\\e/xample.com', 'domain w/ path separators (absolute request)', 400, None),
 (184, 185, 'h', '..examp-LE.com', 'domain w/ double dot (host header)', 400, None),
 (186, 187, 'a', 'com.exa-m.45..:', 'domain w/ double dot (absolute request)', 400, None),
 (190, 191, 'h', '[abcd::e\\f98:0/:7654:321]', 'ipv6 literal w/ path separators (host header)', 400, None),
 (192, 193, 'a', '[abcd\\::ef98:0:7654:321/]:12', 'ipv6 literal w/ path separators (absolute request)', 400, None),
 (198, 199, 'h', '[abcd::ef98:0:7654:321].', 'ipv6 literal w/ ending dot w/o port(host header)', 400, '1.29.4'),
 (200, 201, 'h', '[abcd::ef98:0:7654:321].:98', 'ipv6 literal w/ ending dot w/port (host header)', 400, '1.29.4'),
 (205, 206, 'a', '[abcd::ef98:0:7654:321].', 'ipv6 literal w/ ending dot w/o port(absolute request)', 400, None),
 (207, 208, 'a', '[abcd::ef98:0:7654:321].:98', 'ipv6 literal w/ ending dot w/port (absolute request)', 400, None),
 (210, 211, 'h', '[abcd::ef98:0:7654:321]..:98', 'ipv6 literal w/ double dot (host header)', 400, None),
 (212, 213, 'a', '[ab..cd::ef98:0:7654:321]', 'ipv6 literal w/ double dot (absolute request)', 400, None),
 (218, 219, 'h', 'extra[abcd::ef98:0:7654:321]:98', 'ipv6 literal w/ leading alnum (host header)', 400, '1.29.4'),
 (223, 224, 'a', 'extra[abcd::ef98:0:7654:321]', 'ipv6 literal w/ leading alnum (absolute request)', 400, None),
 (229, 230, 'h', '[abcd::ef98:0:7654:321', 'ipv6 literal missing bracket (host header)', 400, '1.29.4'),
 (234, 235, 'a', '[abcd::ef98:0:7654:321', 'ipv6 literal missing bracket (absolute request)', 400, None),
 (250, 255, 'h', FUT, 'IPvFuture all symbols (host header)', FUT.lower(), None),
 (257, 262, 'a', FUT, 'IPvFuture all symbols (absolute request)', FUT.lower(), None),
 (264, 264, 'h', 'localhost\nHost: again', 'host repeat', 400, None),
 (265, 265, 'h', 'localhost\x02', 'control', 400, None),
]
assert len(host_rows) == 60
PERL_SPECIAL = {264: '"localhost\\nHost: again"', 265: '"localhost\\x02"'}
for a, b, fn, h, desc, exp, since in host_rows:
    # The host argument must appear in the cited Perl lines next to the right helper.
    text = "\n".join(lines(F)[a - 1:b])
    assert ('http_host_header(' if fn == 'h' else 'http_absolute_path(') in text, (a, fn)
    if a in PERL_SPECIAL:
        assert PERL_SPECIAL[a] in text
    elif h != FUT:
        assert "'" + h + "'" in text, (a, h)
    else:
        assert "'[v0123456789aBcDeF.!$&\\'()*+,;=-._~AbCdEfGhIjKlMnOpQrStUvWxYz'" in text
        assert "'0123456789:]'" in text
    assert (", 1)" in text) == (exp == 400), (a, exp)
    req = hh(h) if fn == 'h' else ha(h)
    if exp == 400:
        ng = N("Asserts a 400 status line. No directive involved.", status=400, closes=True, served=1)
    else:
        assert f"'{exp}'" in text.replace("\\'", "'").replace("'\n\t. '", ""), (a, exp)
        ng = N("Asserts the reply body equals the normalised host `%s`. The 200 and the body come from "
               "`return 200 $host`; only acceptance and the normalised value are parser behaviour." % exp,
               status=200, config_status=True, closes=True, served=1, host=exp)
    if since:
        ng["since"] = since
    case(F, a, b, desc, req, "host", ng, "1.0",
         adapted=req if fn == 'h' else None, helper=HH if fn == 'h' else HA)

# ================================================================ http_uri.t
F = "http_uri.t"


def uri(a, b, target, desc, ng, perl=None):
    text = "\n".join(lines(F)[a - 1:b])
    assert (perl or f"http_get('{target}')") in text, (a, target)
    case(F, a, b, desc, http_get(target), "request-line", ng, "1.0", needle=f"'{desc}'")


def B400():
    return N("Asserts `400 Bad`. No directive involved.", status=400, closes=True, served=1)


def ok204(what):
    return N(f"Asserts {what}. The 204 and the echo headers come from `return 204` and `add_header`; "
             "only acceptance and the normalised path are parser behaviour.",
             status=204, config_status=True, closes=True, served=1)


uri(55, 55, '/foo/bar%', 'percent', B400())
uri(56, 56, '/foo/bar%1', 'percent digit', B400())
uri(58, 58, '/foo/bar/.?args', 'dot args', ok204("`$uri` is `/foo/bar/`"))
uri(59, 59, '/foo/bar/.#frag', 'dot frag', ok204("`$uri` is `/foo/bar/`"))
uri(60, 60, '/foo/bar/..?args', 'dot dot args', ok204("`$uri` is `/foo/`"))
uri(61, 61, '/foo/bar/..#frag', 'dot dot frag', ok204("`$uri` is `/foo/`"))
uri(62, 62, '/foo/bar/.', 'trailing dot', ok204("`$uri` is `/foo/bar/`"))
uri(63, 63, '/foo/bar/..', 'trailing dot dot', ok204("`$uri` is `/foo/`"))
uri(65, 65, 'http://localhost', 'absolute', ok204("`$uri` is `/`"))
uri(66, 66, 'http://localhost/', 'absolute slash', ok204("`$uri` is `/`"))
uri(67, 68, 'http://localhost?args', 'absolute args', ok204("`$uri` is `/` and `$args` is `args`"))
uri(69, 70, 'http://localhost?args#frag', 'absolute args and frag', ok204("`$uri` is `/` and `$args` is `args`"))
uri(72, 72, 'http://localhost:8080', 'port', ok204("`$uri` is `/`"))
uri(73, 73, 'http://localhost:8080/', 'port slash', ok204("`$uri` is `/`"))
uri(74, 75, 'http://localhost:8080?args', 'port args', ok204("`$uri` is `/` and `$args` is `args`"))
uri(76, 77, 'http://localhost:8080?args#frag', 'port args and frag', ok204("`$uri` is `/` and `$args` is `args`"))
uri(79, 79, '/ /', 'space', B400())
uri(80, 80, '/\x02', 'control', B400(), perl='http_get("/\\x02")')
uri(82, 82, '/%02', 'control escaped', ok204("`$uri` holds the decoded byte 0x02"))

# ================================================================ merge_slashes.t
F = "merge_slashes.t"
for ln, t, d, u in [(55, '/foo//../bar', 'merge slashes', '/foo/bar'),
                    (56, '/foo///../bar', 'merge slashes 2', '/foo//bar')]:
    assert f"http_get('{t}')" in lines(F)[ln - 1]
    case(F, ln, ln, d, http_get(t), "request-line",
         N(f"Asserts `$uri` is `{u}`. Depends on `merge_slashes off`, `add_header` and `return 204`.",
           status=204, config_status=True, closes=True, served=1), "1.0", needle=f"'{d}'")

# ================================================================ http_method.t
F = "http_method.t"


def meth(a, b, line, desc, status, since=None):
    assert lines(F)[a] == line, (a, line)
    ng = N(f"Asserts a {status} status line. No directive involved. The request is HTTP/1.1 with no "
           "`Connection: close`; the helper reads to end of stream, so the test only passes if nginx closes.",
           status=status, closes=True, served=1)
    if since:
        ng["since"] = since
    case(F, a, b, desc, f"{line}\nHost: localhost\n\n", "request-line", ng, "1.1", needle=f"'{desc}'")


meth(52, 56, "TRACE / HTTP/1.1", "trace", 405)
meth(61, 65, "CONNECT localhost:8080 HTTP/1.1", "connect", 405, "1.29.3")
meth(67, 71, "CONNECT / HTTP/1.1", "connect uri", 400, "1.29.3")
meth(75, 79, "CONNECT localhost HTTP/1.1", "connect no port", 400)

# ================================================================ http_max_headers.t
F = "http_max_headers.t"


def mh(count):
    extra = "\n".join(f"X-Blah: {i}" for i in range(1, count))
    return f"GET / HTTP/1.0\nHost: localhost\n{extra}\n\n"


r = mh(5)
case(F, 57, 57, "max headers", r, "limits",
     N("Five header lines are served. Depends on `max_headers 5`; the 200 comes from an empty static index.html.",
       status=200, config_status=True, closes=True, served=1), "1.0", adapted=r, helper=(62, 72),
     needle="get('/', 5)")
r = mh(6)
case(F, 58, 58, "max headers reached", r, "limits",
     N("Six header lines get `400 Bad`. Depends on `max_headers 5`.",
       status=400, closes=True, served=1), "1.0", adapted=r, helper=(62, 72), needle="get('/', 6)")

# ================================================================ ignore_invalid_headers.t
F = "ignore_invalid_headers.t"


def iih(a, b, hdr, desc, since=None):
    req = 'GET / HTTP/1.0' + CRLF + hdr + CRLF + CRLF
    ng = N("Asserts `400 Bad`. The test calls these always invalid header characters, so "
           "`ignore_invalid_headers off` on this server does not matter. The request has no Host line.",
           status=400, closes=True, served=1)
    if since:
        ng["since"] = since
    case(F, a, b, desc, req, "headers", ng, "1.0", adapted=req, needle=f"'{desc}'")


iih(121, 127, ':foo: x-bar', 'colon first')
iih(129, 135, ' foo: x-bar', 'space')
iih(137, 143, 'foo\x02: x-bar', 'control')
iih(148, 154, 'foo', 'no colon', '1.31.9')
for ln, hdr, desc, src in [(111, 'x_foo: x-bar', 'on - underscore', (86, 87)),
                           (112, '_foo: x-bar', 'on - underscore first', (88, 89))]:
    assert hdr in "\n".join(lines(F)[src[0] - 1:src[1]])
    req = 'GET / HTTP/1.0' + CRLF + hdr + CRLF + CRLF
    case(F, ln, ln, desc, req, "headers",
         N("With the default `ignore_invalid_headers on` the test asserts only that the upstream did not see "
           "`x-bar`. It would also pass if nginx refused the request, so the test does not show that the request "
           "is served. The request has no Host line.",
           header_dropped=True), "1.0", adapted=req,
         helper=src, needle=f"'{desc}'")

# ================================================================ http_expect_100_continue.t
F = "http_expect_100_continue.t"


def e100(t, ver, value='100-continue'):
    return f"POST {t} HTTP/{ver}\nHost: localhost\nExpect: {value}\nContent-Length: 0\nConnection: close\n\n"


EH = (94, 105)
case(F, 55, 55, "expect 100 continue", e100('/', '1.1'), "expect",
     N("Asserts a 100 interim reply. The final status is not asserted; the location proxies to a static path.",
       interim100=True, closes=True), "1.1", adapted=e100('/echo', '1.1'), helper=EH,
     needle="http_100_request('/', '1.1'), qr/ 100 /, 'expect 100 continue'")
case(F, 59, 60, "expect 100 continue case-insensitive", e100('/', '1.1', '100-Continue'), "expect",
     N("Asserts a 100 interim reply for `Expect: 100-Continue`. The final status is not asserted.",
       interim100=True, closes=True), "1.1", adapted=e100('/echo', '1.1', '100-Continue'), helper=EH)
case(F, 70, 70, "no 100 continue via http 1.0", e100('/', '1.0'), "expect",
     N("Asserts no 100 interim reply to an HTTP/1.0 request. The final status is not asserted.",
       interim100=False), "1.0", adapted=e100('/echo', '1.0'), helper=EH)
case(F, 86, 86, "unknown expectation", e100('/', '1.1', 'unknown'), "expect",
     N("The test wants 417 but marks it TODO with no version, so nginx at the pinned commit is expected not to send 417.",
       status=417, todo=True), "1.1", adapted=e100('/echo', '1.1', 'unknown'), helper=EH)
case(F, 87, 88, "unsupported expectation extension", e100('/', '1.1', 'token=param'), "expect",
     N("The test wants 417 but marks it TODO with no version, so nginx at the pinned commit is expected not to send 417.",
       status=417, todo=True), "1.1", adapted=e100('/echo', '1.1', 'token=param'), helper=EH)

# ================================================================ body.t
F = "body.t"
D = '0123456789'


def cl_body(t, bodies):
    *first, last = bodies
    out = "".join(f"GET {t} HTTP/1.1" + CRLF + "Host: localhost" + CRLF
                  + f"Content-Length: {len(b)}" + CRLF + CRLF + b for b in first)
    return out + (f"GET {t} HTTP/1.1" + CRLF + "Host: localhost" + CRLF + "Connection: close" + CRLF
                  + f"Content-Length: {len(last)}" + CRLF + CRLF + last)


BH = (197, 213)
bs = [D * 128]
case(F, 131, 131, "body too large", cl_body('/large', bs), "limits",
     N("A 1280 byte body gets 413. Depends on `client_max_body_size 1k` in that location.",
       status=413, closes=True, served=1), "1.1", adapted=cl_body('/', bs), helper=BH)
bs = [D, D * 128, D * 512, 'foobar']
case(F, 140, 142, "body discard", cl_body('/discard', bs), "persistence",
     N("Four pipelined GETs with Content-Length bodies of 10, 1280, 5120 and 6 bytes. Asserts four `TEST` "
       "replies. The body is discarded by `return 200`; `client_header_buffer_size 1k` shapes how nginx reads them.",
       status=200, config_status=True, closes=True, served=4), "1.1", adapted=cl_body('/', bs), helper=BH,
     needle="'body discard'")
bs = [D * 128, D * 512, D, 'foobar']
case(F, 143, 145, "body discard 2", cl_body('/discard', bs), "persistence",
     N("Four pipelined GETs with Content-Length bodies of 1280, 5120, 10 and 6 bytes. Asserts four `TEST` replies. "
       "The body is discarded by `return 200`.",
       status=200, config_status=True, closes=True, served=4), "1.1", adapted=cl_body('/', bs), helper=BH)


def redir(t1, t2):
    return ('POST ' + t1 + ' HTTP/1.1' + CRLF + 'Host: localhost' + CRLF + 'Content-Length: 10' + CRLF + CRLF
            + '0123456789' + 'GET ' + t2 + ' HTTP/1.0' + CRLF + CRLF)


case(F, 173, 182, "redirect - discard request body", redir('/redirect', '/next'), "framing",
     N("A POST with a 10 byte body is answered by an `error_page` redirect, then a pipelined HTTP/1.0 GET follows. "
       "Asserts no `400 Bad Request` appears, so the unread body was skipped and not parsed as a request. "
       "Depends on `error_page 404` for the first reply and `proxy_pass` for the second.",
       not_status=400), "1.1", adapted=redir('/echo', '/'))

# ================================================================ body_chunked.t
F = "body_chunked.t"


def ch_body(t, bodies):
    *first, last = bodies
    out = "".join(f"GET {t} HTTP/1.1" + CRLF + "Host: localhost" + CRLF + "Transfer-Encoding: chunked" + CRLF + CRLF
                  + "%x" % len(b) + CRLF + b + CRLF + "0" + CRLF + CRLF for b in first)
    return out + (f"GET {t} HTTP/1.1" + CRLF + "Host: localhost" + CRLF + "Connection: close" + CRLF
                  + "Transfer-Encoding: chunked" + CRLF + CRLF
                  + "%x" % len(last) + CRLF + last + CRLF + "0" + CRLF + CRLF)


CH = (200, 220)
bs = [D * 128]
case(F, 121, 121, "body too large", ch_body('/large', bs), "limits",
     N("A 1280 byte chunked body gets 413. Depends on `client_max_body_size 1k` in that location.",
       status=413, closes=True, served=1), "1.1", adapted=ch_body('/', bs), helper=CH)
bs = [D, D * 128, D * 512, 'foobar']
case(F, 130, 132, "chunked body discard", ch_body('/discard', bs), "persistence",
     N("Four pipelined GETs with one-chunk bodies of 10, 1280, 5120 and 6 bytes. Asserts four `TEST` replies. "
       "The body is discarded by `return 200`.",
       status=200, config_status=True, closes=True, served=4), "1.1", adapted=ch_body('/', bs), helper=CH,
     needle="'chunked body discard'")
bs = [D * 128, D * 512, D, 'foobar']
case(F, 133, 135, "chunked body discard 2", ch_body('/discard', bs), "persistence",
     N("Four pipelined GETs with one-chunk bodies of 1280, 5120, 10 and 6 bytes. Asserts four `TEST` replies.",
       status=200, config_status=True, closes=True, served=4), "1.1", adapted=ch_body('/', bs), helper=CH)


def runaway(t):
    return ('GET ' + t + ' HTTP/1.1' + CRLF + 'Host: localhost' + CRLF + 'Connection: close' + CRLF
            + 'Transfer-Encoding: chunked' + CRLF + CRLF + '4' + CRLF + 'SEE-THIS' + CRLF + '0' + CRLF + CRLF)


case(F, 139, 150, "runaway chunk", runaway('/'), "framing",
     N("Chunk size 4 followed by 8 bytes of data gets `400 Bad`. The location reads the body for `proxy_pass`; "
       "the rejection is in the chunk parser.", status=400, closes=True, served=1), "1.1", adapted=runaway('/'),
     needle="'runaway chunk'")
case(F, 152, 163, "runaway chunk discard", runaway('/discard'), "framing",
     N("The same body where the location discards it with `return 200`. Asserts `400 Bad`.",
       status=400, closes=True, served=1), "1.1", adapted=runaway('/'))


def te(enc, ver="1.1"):
    return (f"GET / HTTP/{ver}" + CRLF + "Host: localhost" + CRLF + "Connection: close" + CRLF
            + f"Transfer-Encoding: {enc}" + CRLF + CRLF + "0" + CRLF + CRLF)


TH = (222, 231)


def tec(a, b, enc, desc, status, ver="1.1", crlf=None, extra=""):
    r = te(enc, ver)
    case(F, a, b, desc, r, "framing",
         N(f"Asserts {status}. No directive involved.{extra}", status=status, closes=True, served=1),
         ver, adapted=r, helper=TH, crlf=crlf)


tec(172, 173, 'identity', 'transfer encoding identity', 501)
tec(175, 176, "chunked\nTransfer-Encoding: chunked", 'transfer encoding repeat', 400, crlf=True,
    extra=" The second Transfer-Encoding line follows a bare LF, because the test passes `\\n` inside the header value.")
tec(178, 179, 'chunked, identity', 'transfer encoding list', 501)
tec(181, 182, "chunked\nContent-Length: 5", 'transfer encoding with content-length', 400, crlf=True,
    extra=" The Content-Length line follows a bare LF, because the test passes `\\n` inside the header value.")
tec(184, 185, 'chunked', 'transfer encoding in HTTP/1.0 requests', 400, ver="1.0")

# ================================================================ perl.t
F = "perl.t"


def badchunk(t):
    return ('GET ' + t + ' HTTP/1.1' + CRLF + 'Host: localhost' + CRLF + 'Connection: close' + CRLF
            + 'Transfer-Encoding: chunked' + CRLF + CRLF + 'ak' + CRLF + '1234567890' + CRLF + '0' + CRLF + CRLF)


case(F, 300, 308, "perl body discard bad chunk", badchunk('/discard'), "framing",
     N("Chunk size `ak` gets `400 Bad Request`. The location is an embedded Perl handler that discards the body; "
       "the rejection is in nginx's chunk parser.", status=400, closes=True, served=1), "1.1", adapted=badchunk('/'))
case(F, 310, 318, "perl body bad chunk", badchunk('/body'), "framing",
     N("Chunk size `ak` gets `400 Bad Request`. The location is an embedded Perl handler that reads the body.",
       status=400, closes=True, served=1), "1.1", adapted=badchunk('/'))
for a in (300, 310):
    t = "\n".join(lines(F)[a - 1:a + 8])
    assert "'ak' . CRLF" in t and ("/discard" if a == 300 else "/body") in t

# ================================================================ client_body_early_read.t
F = "client_body_early_read.t"


def post_body(t, body):
    return f"POST {t} HTTP/1.0" + CRLF + "Host: localhost" + CRLF + f"Content-Length: {len(body)}" + CRLF + CRLF + body


def post_chunked(t, body):
    return (f"POST {t} HTTP/1.1" + CRLF + "Host: localhost" + CRLF + "Connection: close" + CRLF
            + "Transfer-Encoding: chunked" + CRLF + CRLF + "%x" % len(body) + CRLF + body + CRLF + "0" + CRLF + CRLF)


def pipelined(t, b1, b2):
    return (f"POST {t} HTTP/1.1" + CRLF + "Host: localhost" + CRLF + f"Content-Length: {len(b1)}" + CRLF + CRLF + b1
            + f"POST {t} HTTP/1.1" + CRLF + "Host: localhost" + CRLF + "Connection: close" + CRLF
            + f"Content-Length: {len(b2)}" + CRLF + CRLF + b2)


def expect(t, body):
    return (f"POST {t} HTTP/1.1" + CRLF + "Host: localhost" + CRLF + "Connection: close" + CRLF
            + "Expect: 100-continue" + CRLF + f"Content-Length: {len(body)}" + CRLF + CRLF + body)


PB, PC, PP, PE = (183, 192), (194, 206), (208, 222), (224, 235)
ECHO = ("The 200 and the echoed body come from `return 200 \"body:$request_body\"` with `client_body_early_read 1` "
        "(nginx 1.31.5 or later).")


def er(a, b, desc, fn, args, ng, ver, helper, kind, needle):
    assert needle in "\n".join(lines(F)[a - 1:b]), (a, needle)
    case(F, a, b, desc, fn(*args), kind, ng, ver, adapted=fn('/echo', *args[1:]), helper=helper,
         needle=f"'{desc}'")


er(124, 125, 'body via return', post_body, ('/', D),
   N("Asserts the reply body echoes the 10 byte request body. " + ECHO,
     status=200, config_status=True, closes=True, served=1, body_echo=True), "1.0", PB, "framing",
   "http_post_body('/', '0123456789', 8080)")
er(137, 137, 'empty body', post_body, ('/', ''),
   N("`Content-Length: 0` is served with an empty echo. " + ECHO,
     status=200, config_status=True, closes=True, served=1), "1.0", PB, "framing",
   "http_post_body('/', '', 8080)")
er(138, 139, 'body exceeds limit', post_body, ('/', 'x' * 300),
   N("A 300 byte body gets 413. Depends on `client_max_body_size 256`.",
     status=413, closes=True, served=1), "1.0", PB, "limits", "http_post_body('/', 'x' x 300, 8080)")
er(140, 141, 'body at exact limit', post_body, ('/', 'x' * 256),
   N("A 256 byte body is served. Depends on `client_max_body_size 256`. " + ECHO,
     status=200, config_status=True, closes=True, served=1, body_echo=True), "1.0", PB, "limits",
   "http_post_body('/', 'x' x 256, 8080)")
er(155, 156, 'chunked body early read', post_chunked, ('/', D),
   N("Asserts the reply echoes a 10 byte one-chunk body. " + ECHO,
     status=200, config_status=True, closes=True, served=1, body_echo=True), "1.1", PC, "framing",
   "http_post_chunked('/', '0123456789', 8080)")
er(157, 158, 'chunked body exceeds limit', post_chunked, ('/less', D * 5),
   N("A 50 byte chunked body gets 413. Depends on `client_max_body_size 10` in that location.",
     status=413, closes=True, served=1), "1.1", PC, "limits", "http_post_chunked('/less', '0123456789' x 5, 8080)")
er(167, 168, 'pipelined early read', pipelined, ('/', D, 'foobar'),
   N("Two pipelined POSTs. Asserts both bodies are echoed in order. " + ECHO,
     status=200, config_status=True, closes=True, served=2, body_echo=True), "1.1", PP, "persistence",
   "http_pipelined('/', '0123456789', 'foobar', 8080)")
er(169, 170, 'pipelined mixed sizes', pipelined, ('/', D * 12, 'foobar'),
   N("Two pipelined POSTs with 120 and 6 byte bodies. Asserts both are echoed in order. " + ECHO,
     status=200, config_status=True, closes=True, served=2, body_echo=True), "1.1", PP, "persistence",
   "http_pipelined('/', '0123456789' x 12, 'foobar', 8080)")
er(172, 173, 'expect continue', expect, ('/', D),
   N("Asserts `100 Continue` and then 200. The test writes the head and the body in two back-to-back writes "
     "without waiting for the 100; here they are one string. " + ECHO,
     status=200, config_status=True, interim100=True, closes=True, served=1), "1.1", PE, "expect",
   "http_expect('/', '0123456789', 8080)")
er(174, 176, 'expect continue too large', expect, ('/', 'x' * 300),
   N("Asserts 413 and no `100 Continue`. Depends on `client_max_body_size 256`. The test writes the head and the "
     "body in two back-to-back writes; here they are one string.",
     status=413, interim100=False, closes=True, served=1), "1.1", PE, "expect",
   "http_expect('/', 'x' x 300, 8080)")

# ================================================================ http_header_buffers.t
F = "http_header_buffers.t"
X20 = "1234567890" * 20
LIM = (" Depends on `client_header_buffer_size 128` and `large_client_header_buffers 5 256`; the 204 and the echo "
       "headers come from `return 204` and `add_header`.")
r = "GET / HTTP/1.0" + CRLF + "Host: foo" + CRLF + "X-Foo: foo" + X20 + "bar" + CRLF + CRLF
case(F, 132, 137, "long header", r, "limits",
     N("A 206 byte header value is served and echoed whole." + LIM,
       status=204, config_status=True, closes=True, served=1), "1.0", adapted=r)
r = "GET /foo" + X20 + "bar HTTP/1.0" + CRLF + "Host: foo" + CRLF + CRLF
case(F, 139, 143, "long request line", r, "limits",
     N("A 207 byte request target is served and echoed whole." + LIM,
       status=204, config_status=True, closes=True, served=1), "1.0")
P1 = "GET / HTTP/1.1" + CRLF + "Host: foo" + CRLF + ("X-Foo: " + X20 + CRLF) * 3 + CRLF
r = (P1 + "GET / HTTP/1.1" + CRLF + "Host: foo" + CRLF + "Connection: close" + CRLF
     + "X-Foo: foo" + X20 + "bar" + CRLF + CRLF)
case(F, 148, 160, "long header after pipelining", r, "limits",
     N("Two pipelined requests with long headers. Asserts the second reply echoes its long header." + LIM,
       status=204, config_status=True, closes=True, served=2), "1.1", adapted=r)
r = P1 + "GET /foo" + X20 + "bar HTTP/1.1" + CRLF + "Host: foo" + CRLF + "Connection: close" + CRLF + CRLF
case(F, 162, 173, "long request line after pipelining", r, "limits",
     N("Two pipelined requests, the second with a 207 byte target. Asserts the second reply echoes it." + LIM,
       status=204, config_status=True, closes=True, served=2), "1.1")

# ================================================================ http_headers_multi.t
F = "http_headers_multi.t"
MH = (298, 306)


def mget(t, *h):
    return (f"GET {t} HTTP/1.1" + CRLF + 'Host: localhost' + CRLF + 'Connection: close' + CRLF
            + CRLF.join(h) + CRLF + CRLF)


def multi(a, b, t, hs, desc, status, kind, note, name=None, cfg=False, perl=None):
    text = "\n".join(lines(F)[a - 1:b])
    assert f"get('{t}'" in text, (a, t)
    for h in ([perl] if perl else hs):
        assert h in text, (a, h)
    ng = N(note, status=status, closes=True, served=1)
    if cfg:
        ng["config_status"] = True
    case(F, a, b, desc, mget(t, *hs), kind, ng, "1.1", adapted=mget('/', *hs), helper=MH, name=name)


ACC = (" The status comes from `return 204`, here or in the proxied location. The test asserts the combined "
       "value in an echo header.")
multi(144, 145, '/', ['X-Forwarded-For: foo', 'X-Forwarded-For: bar', 'X-Forwarded-For: bazz'],
      'multi $http_x_forwarded_for', 204, "headers",
      "Three X-Forwarded-For lines are accepted and joined with `, `." + ACC,
      name=F + ": multi $http_x_forwarded_for (line 144)", cfg=True,
      perl='map { "X-Forwarded-For: $_" } qw/ foo bar bazz /')
multi(146, 147, '/', ['Cookie: foo=1', 'Cookie: bar=2', 'Cookie: bazz=3'], 'multi $http_cookie', 204, "headers",
      "Three Cookie lines are accepted and joined with `; `." + ACC,
      name=F + ": multi $http_cookie (line 146)", cfg=True)
multi(148, 149, '/', ['Foo: foo', 'Foo: bar', 'Foo: bazz'], 'multi $http_foo', 204, "headers",
      "Three lines of an unknown header are accepted and joined with `, `." + ACC, cfg=True)
multi(225, 226, '/v', ['Host: foo', 'Host: bar'], 'duplicate host rejected', 400, "host",
      "Three Host lines in all get `400 Bad`. No directive involved.",
      name=F + ": duplicate host rejected (line 225)")
multi(227, 228, '/v', ['User-Agent: foo', 'User-Agent: bar'], 'multi $http_user_agent (invalid)', 204, "headers",
      "Two User-Agent lines are accepted." + ACC, cfg=True)
multi(229, 230, '/v', ['Referer: foo', 'Referer: bar'], 'multi $http_referer (invalid)', 204, "headers",
      "Two Referer lines are accepted." + ACC, cfg=True)
multi(243, 244, '/v', ['Content-Length: 0'], '$content_length', 204, "framing",
      "A GET with `Content-Length: 0` is accepted." + ACC, cfg=True)
multi(245, 246, '/v', ['Content-Length: 0', 'Content-Length: 0'], 'duplicate Content-Length rejected', 400, "framing",
      "Two identical Content-Length lines get `400 Bad`. No directive involved.",
      name=F + ": duplicate Content-Length rejected (line 245)")
multi(250, 251, '/v', ['Content-Type: foo', 'Content-Type: bar'], 'multi $content_type (invalid)', 204, "headers",
      "Two Content-Type lines are accepted." + ACC, cfg=True)
multi(263, 265, '/v', ['Authorization: Basic dXNlcjpzZWNyZXQ=', 'Authorization: Basic dXNlcjpzZWNyZXQ='],
      'duplicate authorization rejected', 400, "headers",
      "Two identical Authorization lines get `400 Bad`. No directive involved.")
UNIQ = "The test lists this header as required to be unique. Two lines get `400 Bad`. No directive involved."
for a, hname, kind in [(273, 'Host', 'host'), (275, 'If-Modified-Since', 'headers'),
                       (277, 'If-Unmodified-Since', 'headers'), (279, 'If-Match', 'headers'),
                       (281, 'If-None-Match', 'headers'), (283, 'Content-Length', 'framing'),
                       (285, 'Content-Range', 'headers'), (287, 'If-Range', 'headers'),
                       (289, 'Transfer-Encoding', 'framing'), (291, 'Expect', 'expect'),
                       (293, 'Authorization', 'headers')]:
    hs = ['Content-Length: 0', 'Content-Length: 0'] if hname == 'Content-Length' else [f'{hname}: foo', f'{hname}: bar']
    desc = f'duplicate {hname} rejected'
    nm = F + f": {desc} (line {a})" if hname == 'Content-Length' else None
    note = UNIQ if hname != 'Host' else "Three Host lines in all get `400 Bad`. No directive involved."
    multi(a, a + 1, '/d', hs, desc, 400, kind, note, name=nm)
r = "GET /v HTTP/1.0" + CRLF + CRLF
case(F, 253, 254, "$host from server_name", r, "host",
     N("An HTTP/1.0 request with no Host line is accepted; `$host` falls back to `server_name`. The status comes "
       "from the proxied `return 204`.",
       status=204, config_status=True, closes=True, served=1), "1.0", adapted="GET / HTTP/1.0" + CRLF + CRLF)
r = "GET /v HTTP/1.0" + CRLF + "Host: foo" + CRLF + CRLF
case(F, 255, 256, "'$host'", r, "host",
     N("An HTTP/1.0 request with `Host: foo` is accepted. The status comes from the proxied `return 204`.",
       status=204, config_status=True, closes=True, served=1), "1.0",
     adapted="GET / HTTP/1.0" + CRLF + "Host: foo" + CRLF + CRLF, name=F + ": $host")
r = "GET /v HTTP/1.0" + CRLF + "Host: foo" + CRLF + "Host: bar" + CRLF + CRLF
case(F, 257, 259, "duplicate host rejected", r, "host",
     N("Two Host lines in an HTTP/1.0 request get `400 Bad`. No directive involved.",
       status=400, closes=True, served=1), "1.0",
     adapted="GET / HTTP/1.0" + CRLF + "Host: foo" + CRLF + "Host: bar" + CRLF + CRLF,
     name=F + ": duplicate host rejected (line 257)")

# ================================================================ http_keepalive.t
F = "http_keepalive.t"
r = "GET / HTTP/1.1\nHost: localhost\nUser-Agent: \n\n"
case(F, 94, 94, "keepalive request", r, "persistence",
     N("Asserts the reply carries `Connection: keep-alive`. The test reads only to the end of the reply head, "
       "so staying open is implied by that header and not observed. `keepalive_requests 2` and "
       "`keepalive_timeout 1 9` apply; the 200 comes from an empty static index.html. The User-Agent value is "
       "empty, which leaves a trailing space.",
       status=200, config_status=True, closes=False, served=1), "1.1", adapted=r, helper=(160, 188))

# ================================================================ http_request_port.t
F = "http_request_port.t"
STAT = " The 200 comes from an empty static index.html; `$request_port` is echoed by `add_header`."
case(F, 58, 58, "absolute uri", "GET http://localhost:8080 HTTP/1.0\nHost: localhost\n\n", "host",
     N("Absolute-form with a port and no path is accepted; the port is taken from the target." + STAT,
       status=200, config_status=True, closes=True, served=1), "1.0", helper=(78, 85),
     needle="http_absolute_path('localhost:8080'), qr/:8080/, 'absolute uri'")
r = "GET / HTTP/1.0\nHost: localhost:8080\n\n"
case(F, 59, 59, "host header", r, "host",
     N("A Host line with a port is accepted; the port is taken from it." + STAT,
       status=200, config_status=True, closes=True, served=1), "1.0", adapted=r, helper=(69, 76),
     needle="http_host_header('localhost:8080'), qr/:8080/, 'host header'")
assert lines(F)[61:63] == ["GET http://localhost:8080 HTTP/1.0", "Host: localhost:9000"]
case(F, 61, 65, "precedence", "GET http://localhost:8080 HTTP/1.0\nHost: localhost:9000\n\n", "host",
     N("The target says port 8080 and the Host line says 9000. The request is accepted and the target wins." + STAT,
       status=200, config_status=True, closes=True, served=1), "1.0")

# ================================================================ tunnel.t
F = "tunnel.t"


def conn(host, ver='1.1'):
    return f"CONNECT {host} HTTP/{ver}\nHost: {host}\n\n"


TN = (" The Host line repeats the same text as the target, so the test does not show which of the two nginx "
      "rejects. Needs the `tunnel` module; `tunnel_pass` is on for CONNECT. The test stops reading at the end of "
      "the reply head and then closes, so it does not observe a close.")
DYN = " The test builds the port with `port(8083)`, which is 8083 unless that port is taken."


def tun(a, b, host, desc, perl, status=400, since=None, ver='1.1', dyn=True, extra=""):
    assert perl in "\n".join(lines(F)[a - 1:b]), (a, perl)
    ng = N(f"Asserts {status}." + extra + (DYN if dyn else "") + TN, status=status, served=1)
    if dyn:
        ng["dynamic_port"] = True
    if since:
        ng["since"] = since
    case(F, a, b, desc, conn(host, ver), "request-line", ng, ver, helper=(173, 182), needle=f"'{desc}'")


tun(103, 104, "example.net:8083/", "CONNECT URI", '"example.net:$p/"')
tun(105, 106, "example.net:8083?", "CONNECT URI with query", '"example.net:$p?"')
tun(107, 108, "example.net:8083#", "CONNECT URI with fragment", '"example.net:$p#"')
tun(109, 110, "user:pass@example.net:8083", "CONNECT URI with userinfo", '"user:pass\\@example.net:$p"')
tun(111, 112, "http://example.net:8083", "CONNECT URI with scheme", '"http://example.net:$p"')
tun(113, 114, "example.net", "CONNECT no colon", "'example.net'", dyn=False)
tun(119, 120, "example.net:", "CONNECT no port", "'example.net:'", since="1.31.0", dyn=False)
tun(123, 124, ":8083", "CONNECT no host", '":$p"')
tun(125, 126, ":", "CONNECT no host and port", "':'", dyn=False)
tun(127, 128, "example.net:65536", "CONNECT wrong port", "'example.net:65536'", dyn=False)
tun(129, 130, "example.net:$p", "CONNECT rubbish port", "'example.net:$p'", dyn=False,
    extra=" The Perl string is single-quoted, so the port is the literal text `$p`.")
tun(131, 132, "127.0.0.1:8083", "CONNECT HTTP/1.0 not allowed", '"127.0.0.1:$p", port(8080), http_ver => \'1.0\'',
    status=405, ver='1.0', extra=" CONNECT over HTTP/1.0 is refused even with a valid authority.")

# ================================================================ control_api.t
F = "control_api.t"
RAW = (310, 314)
CA = (" This is nginx's control API listener (`-l`, `src/os/unix/ngx_control.c`), which has its own small request "
      "parser, not the main HTTP parser. `$v` in the test is the API version, `1` at the pinned nginx commit.")


def raw(line):
    return line + CRLF + 'Host: localhost' + CRLF + CRLF


def ca(a, b, desc, req, status, perl, kind="request-line", adapted=None, helper=RAW, since=None,
       version="1.0", note="", crlf=None):
    assert perl in "\n".join(lines(F)[a - 1:b]), (a, perl)
    ng = N(f"Asserts {status}.{note}" + CA, status=status, closes=True, served=1, parser="control-api")
    if status in (200, 404):
        ng["config_status"] = True
    if since:
        ng["since"] = since
    if "port(8080)" in note:
        ng["dynamic_port"] = True
    case(F, a, b, desc, req, kind, ng, version, adapted=adapted, helper=helper, needle=f"'{desc}'", crlf=crlf)


def rawc(a, b, desc, line, status, perl=None, **kw):
    """A raw("...") case; perl is the Perl source of the argument."""
    perl = perl or line.replace("/1/", "/$v/").replace("/1 ", "/$v ")
    ca(a, b, desc, raw(line), status, f'raw("{perl}")', **kw)


def ver(a, desc, proto, status, version):
    rawc(a, a, desc, f"GET /1/nginx {proto}", status, adapted=raw(f"GET / {proto}"), version=version)


rawc(117, 117, 'unknown method', "foo /1/ HTTP/1.0", 400, adapted=raw("foo / HTTP/1.0"),
     note=" The method is lower case.")
ca(166, 166, 'bare CRLF rejected', CRLF, 400, "http(CRLF)", helper=None, version="none",
   note=" The whole request is one CRLF.")
ver(212, 'HTTP/1.1', 'HTTP/1.1', 200, "1.1")
ver(213, 'unsupported minor ver', 'HTTP/1.2', 400, "1.2")
ver(214, 'multi-digit minor ver', 'HTTP/1.10', 400, "1.10")
ver(215, 'HTTP/2.0 rejected', 'HTTP/2.0', 400, "2.0")
ver(216, 'minor ver overflow', 'HTTP/1.1000', 400, "1.1000")
rawc(218, 218, 'HTTP/0.9 rejected', "GET /1/nginx", 400, adapted=raw("GET /"), version="0.9",
     note=" The request line has no version and is followed by a Host line.")
rawc(219, 219, 'HTTP/0.9 PATCH rejected', "PATCH /1/control/config", 400, adapted=raw("PATCH /"), version="0.9",
     note=" The request line has no version and is followed by a Host line.")
rawc(220, 221, 'absolute URI', "GET http://localhost/1/nginx HTTP/1.0", 200)
rawc(222, 223, 'bad schema slashes', "GET http:/localhost/1/nginx HTTP/1.0", 400)
rawc(224, 225, 'bad schema slash', "GET http:x/localhost/1/nginx HTTP/1.0", 400)
rawc(226, 227, 'bad char in schema', "GET http_x://localhost/1/nginx HTTP/1.0", 400)
rawc(228, 228, 'URI without slash', "GET 1/nginx HTTP/1.0", 400, perl="GET 1/nginx HTTP/1.0")
rawc(229, 229, 'no path', "GET http://localhost HTTP/1.0", 200)
rawc(230, 231, 'no path with args', "GET http://localhost?arg=val HTTP/1.0", 200)
PORTN = " The test builds the port with `port(8080)`, which is 8080 unless that port is taken."
rawc(232, 232, 'no path with port', "GET http://localhost:8080 HTTP/1.0", 200,
     perl="GET http://localhost:$p HTTP/1.0", note=PORTN)
rawc(233, 234, 'no path with port and args', "GET http://localhost:8080?arg=val HTTP/1.0", 200,
     perl="GET http://localhost:$p?arg=val HTTP/1.0", note=PORTN)
rawc(235, 236, 'non-numeric port', "GET http://localhost:abc/1/nginx HTTP/1.0", 400)
rawc(237, 237, 'percent in URI', "GET /1/ngi%78 HTTP/1.0", 400,
     note=" The control API refuses any percent sign; the main nginx parser decodes them (see http_uri.t).")
rawc(238, 238, 'fragment in URI', "GET /1/nginx# HTTP/1.0", 400,
     note=" The main nginx parser accepts a fragment (see http_uri.t).")
rawc(239, 239, 'spaces before URI', "GET   /1/nginx HTTP/1.0", 200, adapted=raw("GET   / HTTP/1.0"),
     note=" Three spaces separate the method and the target.")
ca(240, 240, 'CR no LF', "GET /1/nginx HTTP/1.0\rX" + CRLF, 400, 'http("GET /$v/nginx HTTP/1.0\\rX" . CRLF)',
   adapted="GET / HTTP/1.0\rX" + CRLF, helper=None,
   note=" A CR is followed by `X`. The request has no Host line and no blank line.")
ca(241, 241, 'leading space', " /1/nginx HTTP/1.0" + CRLF, 400, 'http(" /$v/nginx HTTP/1.0" . CRLF)',
   adapted=" / HTTP/1.0" + CRLF, helper=None,
   note=" The line starts with a space where the method should be. No blank line follows.")
ca(242, 242, 'only spaces', '   ' + CRLF + CRLF, 400, "http('   ' . CRLF . CRLF)", helper=None, version="none")
ca(247, 247, 'oversize request', 'GET /' + 'x' * 1048 + CRLF, 400, "http('GET /' . 'x' x 1048 . CRLF)",
   kind="limits", helper=None, since="1.31.9", version="0.9",
   note=" A 1053 byte line with no version and no blank line. The limit belongs to the control API's fixed buffer.")
rawc(250, 250, 'extra space before HTTP', "GET /1/nginx  HTTP/1.0", 200, adapted=raw("GET /  HTTP/1.0"),
     note=" Two spaces separate the target and the version.")
for a, desc, proto in [(251, 'bad protocol', 'XTTP/1.0'), (252, 'bad protocol 2nd char', 'HXTP/1.0'),
                       (253, 'bad protocol 3rd char', 'HTXP/1.0'), (254, 'bad protocol 4th char', 'HTTX/1.0'),
                       (255, 'bad protocol separator', 'HTTP:1.0'), (256, 'multi-digit major ver', 'HTTP/11.0')]:
    ver(a, desc, proto, 400, "invalid")
ca(257, 257, 'LF without CR', "GET /1/nginx HTTP/1.0\n" + CRLF, 200, 'http("GET /$v/nginx HTTP/1.0\\n" . CRLF)',
   adapted="GET / HTTP/1.0\n" + CRLF, helper=None, crlf=False,
   note=" The request line ends in a bare LF and the blank line is CRLF. There is no Host line.")
rawc(258, 259, 'IPv6 literal host', "GET http://[::1]:8080/1/nginx HTTP/1.0", 200,
     perl="GET http://[::1]:$p/$v/nginx HTTP/1.0", note=PORTN)
LEN = " The bracketed text is not a valid IPv6 address; the control API only checks the characters."
rawc(260, 261, 'IPv6 literal with dash', "GET http://[::1-label]/1/nginx HTTP/1.0", 200, note=LEN)
rawc(262, 263, 'IPv6 literal with sub-delims', "GET http://[::1!sub]/1/nginx HTTP/1.0", 200, note=LEN)
rawc(264, 265, 'invalid char in IPv6 literal', "GET http://[bad@char]/1/nginx HTTP/1.0", 400,
     perl="GET http://[bad\\@char]/$v/nginx HTTP/1.0")
ca(266, 266, 'NUL byte in URI', "GET /1/ngi\x00x HTTP/1.0" + CRLF, 400, 'http("GET /$v/ngi\\x00x HTTP/1.0" . CRLF)',
   helper=None, note=" No Host line and no blank line follow.")
ca(267, 268, 'NUL byte in method', "GE\x00T /1/nginx HTTP/1.0" + CRLF, 400,
   'http("GE\\x00T /$v/nginx HTTP/1.0" . CRLF)', adapted="GE\x00T / HTTP/1.0" + CRLF, helper=None,
   note=" No Host line and no blank line follow.")
ca(269, 270, 'CRLF injection in URI', "GET /1/nginx\r\nX: y HTTP/1.0" + CRLF + CRLF, 400,
   'http("GET /$v/nginx\\r\\nX: y HTTP/1.0" . CRLF . CRLF)', adapted="GET /\r\nX: y HTTP/1.0" + CRLF + CRLF,
   helper=None, version="0.9",
   note=" On the wire this is a request line with no version, then a header line `X: y HTTP/1.0`.")
ca(271, 272, 'UTF-8 bytes in URI', "GET /1/\xd0\xb0\xd0\xb1\xd0\xb2 HTTP/1.0" + CRLF, 404,
   'http("GET /$v/\\xd0\\xb0\\xd0\\xb1\\xd0\\xb2 HTTP/1.0" . CRLF)', helper=None,
   note=" Six raw bytes above 0x7F in the target are accepted and the path is not found. No Host line and no "
        "blank line follow.")
ca(273, 273, 'binary garbage', "\xff\xfe" + CRLF, 400, 'http("\\xff\\xfe" . CRLF)', helper=None, version="none")

# ---------------------------------------------------------------- output
REJECTIONS = {400, 408, 411, 413, 414, 417, 421, 431, 501, 505}   # as in comparison/replay/replay.py


def runner_fields(ng):
    """Rewrite one expectation into the field names replay.py compares."""
    out, inferred = {}, []
    if ng.get("todo"):
        out["wanted_status"] = ng.pop("status")
    if "status" in ng:
        out["status"] = ng["status"]
        if ng.get("config_status"):
            out["statusFrom"] = "handler"
            out["rejected"] = False
        elif ng["status"] in REJECTIONS:
            out["rejected"] = True
    if "not_status" in ng:
        out["not_status"] = ng["not_status"]
        out["rejected"] = False
        inferred.append("rejected")
    if "interim100" in ng:
        out["interim"] = [100] if ng["interim100"] else []
        if ng["interim100"] and "rejected" not in out:
            out["rejected"] = False
            inferred.append("rejected")
    if "closes" in ng:
        out["closes"] = ng["closes"]
        inferred.append("closes")
    if "served" in ng:
        out["served"] = ng["served"]
    for key in ("todo", "since", "parser", "host", "body_echo", "header_dropped", "dynamic_port"):
        if key in ng:
            out[key] = ng[key]
    if inferred:
        out["inferred"] = inferred
    out["note"] = ng["note"]
    return out


def get(d, key):
    return d[key].encode("ascii") if key in d else base64.b64decode(d[key + "Base64"]) if key + "Base64" in d else None


originals = len(cases)
extra = []
for c in cases:
    c["nginx"] = runner_fields(c["nginx"])
    best = get(c, "request")
    for key in ("requestAdaptedCrlf", "requestAdapted", "requestCrlf"):
        alt = get(c, key)
        if alt is not None:
            best = alt
            break
    if best == get(c, "request"):
        continue
    target_changed = "requestAdapted" in c and get(c, "requestAdapted") != get(c, "request")
    crlf_changed = "requestCrlf" in c or "requestCrlfBase64" in c
    tag, text = [], []
    if target_changed:
        ts = sorted(set(re.findall(rb"(?:^|(?<=[A-Za-z\x00])) +(/echo|/)(?=[ \r])", best, re.M)), reverse=True)
        t = " and ".join(x.decode() for x in ts)
        tag.append(ts[0].decode())
        text.append(f"request target changed to {t}, which our example servers serve")
    if crlf_changed:
        tag.append("CRLF")
        text.append("each bare LF changed to CRLF; nginx-tests sends bare LF and the expectation is assumed to carry over")
    d = {"name": c["name"] + " [adapted: " + ", ".join(tag) + "]", "source": c["source"], "kind": c["kind"]}
    put(d, "request", best)
    d["adapted"] = "; ".join(text)
    d["nginx"] = c["nginx"]
    extra.append(d)
cases.extend(extra)
names = [c["name"] for c in cases]
dups = {n for n in names if names.count(n) > 1}
assert not dups, dups
(HERE / "cases.json").write_text(json.dumps(cases, indent=1, ensure_ascii=True) + "\n")
print(originals, "cases from nginx-tests,", len(extra), "adapted copies")
print(dict(Counter(c["kind"] for c in cases[:originals])))
print(dict(Counter(c["name"].split(":")[0] for c in cases[:originals])))
