"""A strict little response reader and a server to talk to."""
import os, re, socket, subprocess, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Server:
    def __enter__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.p = subprocess.Popen([ROOT + "/server", str(self.port)], stderr=open(ROOT + "/test/stderr.log", "w"))
        for _ in range(200):
            try:
                self.dial().close()
                return self
            except OSError:
                time.sleep(.05)
        raise SystemExit("server did not start")

    def __exit__(self, *_):
        self.p.kill()
        self.p.wait()
        log = [l for l in open(ROOT + "/test/stderr.log") if not l.startswith("Picked up")]
        if log:
            print("STDERR:", "".join(log[:40]))

    def dial(self, timeout=10, rcvbuf=None):
        s = socket.socket()
        if rcvbuf:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
        s.settimeout(timeout)
        s.connect(("127.0.0.1", self.port))
        return s

    def rss(self):
        return int(re.search(r"VmRSS:\s+(\d+)", open(f"/proc/{self.p.pid}/status").read())[1]) // 1024


def read_all(s):
    out = b""
    while True:
        d = s.recv(65536)
        if not d:
            return out
        out += d


def parse(data, methods=()):
    """Split raw output into [(status, fields, content)]. Raises on anything malformed."""
    out, i = [], 0
    while data:
        head, sep, rest = data.partition(b"\r\n\r\n")
        assert sep, ("no end of head", data[:200])
        first, *lines = head.split(b"\r\n")
        m = re.fullmatch(rb"HTTP/1\.1 (\d{3}) [ -~]+", first)
        assert m, first
        fields = {}
        for l in lines:
            k, v = l.split(b": ", 1)
            assert k.lower() not in fields
            fields[k.lower().decode()] = v.decode()
        status = int(m[1])
        if status == 100:
            assert not fields
            out.append((100, fields, b""))
            data = rest
            continue
        if status != 503 and status != 408:
            assert re.fullmatch(r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d\d [A-Z][a-z]{2} \d{4} \d\d:\d\d:\d\d GMT", fields["date"])
        n = int(fields["content-length"])
        if i < len(methods) and methods[i] == "HEAD":
            n = 0
        assert len(rest) >= n, "content cut short"
        out.append((status, fields, rest[:n]))
        data = rest[n:]
        i += 1
    return out


def ask(server, raw, methods=(), fin=True):
    with server.dial() as s:
        s.sendall(raw)
        if fin:
            s.shutdown(socket.SHUT_WR)
        return parse(read_all(s), methods)


def get(server, timeout=5):
    t = time.time()
    with server.dial(timeout) as s:
        s.sendall(b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
        r = parse(read_all(s))
    assert [x[0] for x in r] == [200] and r[0][2] == b"Hello World!", r
    return time.time() - t
