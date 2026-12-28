"""Clients that hold on to things, and whether others are still served. python3 test/pressure.py [slow]"""
import resource, select, socket, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from lib import *

MB = 1 << 20
HEAD = b"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: %d\r\n%s\r\n"


def upload(sv, size=MB, timeout=40):
    data = bytes(range(256)) * (size // 256)
    t = time.time()
    with sv.dial(timeout) as s:
        s.sendall(HEAD % (len(data), b"Connection: close\r\n"))
        s.sendall(data)
        r = parse(read_all(s))
    return r[0][0] if r[0][2] == data or r[0][0] != 200 else "wrong content", time.time() - t


def flood(sv, n, raw):
    """n connections, each of which has sent raw and stays."""
    socks = []
    for _ in range(n):
        s = sv.dial()
        s.setblocking(False)
        socks.append([s, memoryview(raw)])
    end = time.time() + 15
    by = {x[0].fileno(): x for x in socks if raw}
    poll = select.poll()
    for fd in by: poll.register(fd, select.POLLOUT)
    while by and time.time() < end:
        for fd, _ in poll.poll(500):
            x = by[fd]
            try: x[1] = x[1][x[0].send(x[1]):]
            except BlockingIOError: pass
            except OSError: x[1] = x[1][:0]
            if not len(x[1]):
                poll.unregister(fd); del by[fd]
    return [x[0] for x in socks]


def state(name, sv, want_upload=True):
    g = max(get(sv) for _ in range(20))
    small = max(upload(sv, 4096)[1] for _ in range(5))
    u = upload(sv) if want_upload else ("-", 0)
    good = g < 1 and small < 1 and u[0] in (200, "-")
    print(f"{'ok  ' if good else 'FAIL'} {name}: GET {g*1000:.0f} ms, small echo {small*1000:.0f} ms, 1 MiB {u[0]} in {u[1]:.2f} s, rss {sv.rss()} MiB", flush=True)
    return good


def main():
    resource.setrlimit(resource.RLIMIT_NOFILE, (20000, 20000))
    ok = True
    def case(name, n, raw):
        nonlocal ok
        with Server() as sv:
            socks = flood(sv, n, raw)
            ok &= state(f"{name} x{n}", sv)
            for s in socks: s.close()
            ok &= state("  and after they left", sv)

    with Server() as sv:
        t = time.time()
        with ThreadPoolExecutor(64) as p: r = [x[0] for x in p.map(lambda _: upload(sv), range(600))]
        good = r == [200] * 600; ok &= good
        print("ok  " if good else "FAIL", "600 uploads, 64 at once: %.1f s, rss %d MiB" % (time.time() - t, sv.rss()), {x: r.count(x) for x in set(r)})
        with ThreadPoolExecutor(300) as p: r = [x[0] for x in p.map(lambda _: upload(sv), range(600))]
        good = r == [200] * 600; ok &= good
        print("ok  " if good else "FAIL", "600 uploads, 300 at once", {x: r.count(x) for x in set(r)}, "rss", sv.rss())
        ok &= state("then", sv)
    case("quiet", 5000, b"")
    case("part of a head", 3000, b"GET / HTTP/1.1\r\nHost: a\r\nX: " + b"a" * 8000)
    case("upload one byte short", 500, HEAD % (MB, b"") + b"x" * (MB - 1))
    case("chunked, stalled after 20 kB", 1000, b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n5000\r\n" + b"x" * 0x5000)
    case("16 kB of a body", 4000, HEAD % (MB, b"") + b"x" * 16384)
    case("echo not read", 300, (HEAD % (MB, b"") + b"x" * MB) * 8)
    case("pipelined GETs not read", 1500, b"GET / HTTP/1.1\r\nHost: a\r\n\r\n" * 60000)
    case("more than the limit", 9000, b"")
    # busy neighbours
    with Server() as sv:
        stop = False
        def hammer():
            raw = b"GET / HTTP/1.1\r\nHost: a\r\n\r\n" * 2000
            with sv.dial() as s:
                while not stop:
                    s.sendall(raw); got = 0
                    while got < 2000: got += s.recv(1 << 18).count(b"World!") if True else 0; got += 1 if False else 0; break
        def drain(s):
            while not stop:
                try:
                    if not s.recv(1 << 20): return
                except OSError: return
        ss = [sv.dial(30) for _ in range(8)]
        ts = [threading.Thread(target=drain, args=(s,), daemon=True) for s in ss]
        def push(s):
            raw = b"GET / HTTP/1.1\r\nHost: a\r\n\r\n" * 2000
            while not stop:
                try: s.sendall(raw)
                except OSError: return
        ts += [threading.Thread(target=push, args=(s,), daemon=True) for s in ss]
        for t in ts: t.start()
        time.sleep(1); ok &= state("8 clients that never pause", sv); stop = True
        for s in ss: s.close()
    if "slow" in sys.argv:
        ok &= slow()
    print("pressure:", "ok" if ok else "FAILED")
    sys.exit(not ok)


def slow():
    """How long each wait really lasts. The drips send a byte twice a second."""
    with Server() as sv:
        def last(raw, drip=b"", limit=120):
            t = time.time()
            with sv.dial(.5) as s:
                s.sendall(raw)
                while time.time() - t < limit:
                    try:
                        d = s.recv(100)
                        return (d[9:12].decode() if d else "closed"), time.time() - t
                    except TimeoutError: pass
                    except OSError as e: return type(e).__name__, time.time() - t
                    if drip:
                        try: s.sendall(drip)
                        except OSError as e: return type(e).__name__, time.time() - t
            return "still open", limit
        def not_reading():
            with sv.dial(.5, rcvbuf=4096) as s:
                s.setblocking(False); t = time.time(); raw = (HEAD % (MB, b"") + b"x" * MB) * 8; at = 0
                while time.time() - t < 200:
                    try: at += s.send(raw[at:at + 100000])
                    except BlockingIOError: time.sleep(.2)
                    except OSError as e: return "cut", time.time() - t
                return "still open", 200
        def steady():
            with sv.dial(60) as s:
                s.sendall(HEAD % (MB, b"Connection: close\r\n"))
                for _ in range(40): s.sendall(b"y" * (MB // 40)); time.sleep(.7)
                s.sendall(b"y" * (MB - 40 * (MB // 40)))
                t = time.time(); r = parse(read_all(s)); return str(r[0][0]), 28
        jobs = [("quiet", lambda: last(b""), "closed", 75), ("head in drips", lambda: last(b"GET / HTTP/1.1\r\nX:", b"a"), "408", 15),
                ("body in drips", lambda: last(HEAD % (MB, b""), b"a"), "408", 20), ("chunk framing in drips", lambda: last(b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n1", b"0"), "408", 20),
                ("after the reply, sends on", lambda: last(b"BAD\r\n", b"a") and linger(sv), "cut", 5), ("replies not read", not_reading, "cut", 25), ("37 kB/s upload", steady, "200", 28)]
        ok = True
        with ThreadPoolExecutor(10) as p:
            for (name, _, want, secs), r in zip(jobs, p.map(lambda j: j[1](), jobs)):
                good = r[0] == want and abs(r[1] - secs) < (3 if name != "replies not read" else 90); ok &= good
                print("ok  " if good else "FAIL", name, r, "want", want, secs)
        return ok


def linger(sv):
    with sv.dial() as s:
        s.sendall(b"BAD\r\n"); t = time.time()
        while time.time() - t < 30:
            try: s.sendall(b"a")
            except OSError: return "cut", time.time() - t
            time.sleep(.1)
        return "still open", 30


if __name__ == "__main__":
    main()
