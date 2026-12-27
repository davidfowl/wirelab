"""Run the shutdown scenario against the C17 listener and write its marks as a Vigil trace.

Usage, from the repository root after `src/c/build.sh core`:
    python3 tests/server/shutdown/vigil/run.py OUT.trace [runs]

The schedule is vigil/models/shutdown.vigil at a hundred times its scale: a
1,000 ms grace, stop at 300 ms, one request that can finish, one that cannot
and one that comes late. Each run is followed by a control whose handler
ignores cancellation, which must miss the stop budget.
"""
import os, socket, subprocess, sys, tempfile, threading, time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
GRACE_MS = 1000
STOP_AT = 0.300
CLIENTS = [(1, 0.100, 600), (2, 0.200, 3000), (3, 0.500, 50)]  # id, when, work in ms
PATIENCE = 5.0  # the scenario's patience


def build(directory):
    exe = os.path.join(directory, "host")
    c = os.path.join(ROOT, "src", "c")
    subprocess.check_call([os.environ.get("CC", "cc"), "-std=c17", "-O1", "-pthread", "-I" + os.path.join(c, "core"),
                           os.path.join(os.path.dirname(__file__), "host.c"),
                           os.path.join(c, "bin", "libwirelab.a"), "-o", exe])
    return exe


def client(port, start, ident, at, work, marks):
    time.sleep(max(0.0, start + at - time.monotonic()))
    marks.append(("asked", ident, time.monotonic_ns()))
    status = b""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=PATIENCE) as s:
            s.sendall(b"GET /work/%d/%d HTTP/1.1\r\nHost: test\r\n\r\n" % (ident, work))
            data = b""
            while b"\r\n\r\n" not in data:
                piece = s.recv(4096)
                if not piece:
                    break
                data += piece
            status = data[9:12]
    except socket.timeout:
        marks.append(("left_in_the_dark", ident, time.monotonic_ns()))
        return
    except OSError:
        pass  # refused or reset: the client has been told and may go elsewhere
    marks.append(("answered" if status == b"200" else "told", ident, time.monotonic_ns()))


def trial(exe, control):
    args = [exe, str(GRACE_MS)] + (["ignore-cancel"] if control else [])
    host = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    port = int(host.stdout.readline().split()[1])
    marks, start = [], time.monotonic()
    threads = [threading.Thread(target=client, args=(port, start, i, at, work, marks)) for i, at, work in CLIENTS]
    for t in threads:
        t.start()
    time.sleep(max(0.0, start + STOP_AT - time.monotonic()))
    host.stdin.write("stop\n")
    host.stdin.flush()
    lines = host.stdout.read().split("\n")
    host.wait()
    for t in threads:
        t.join()
    result = None
    for line in lines:
        if line.startswith("result"):
            result = int(line.split()[1])
        elif line:
            name, at = line.split()
            marks.append((name, None, int(at)))
    marks.sort(key=lambda m: m[2])
    return marks, result


def main():
    out, runs = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 3
    with tempfile.TemporaryDirectory() as directory:
        exe = build(directory)
        text = ["-- Marks of vigil/models/shutdown.vigil recorded from the C17 listener by",
                "-- tests/server/shutdown/vigil/run.py. Times are ns on CLOCK_MONOTONIC.",
                "-- Server marks: started, cut, stop_began, stopped. Client marks: asked,",
                "-- answered (a 200), told (any other reply, or the connection closed or refused).",
                "-- The control's handler ignores cancellation for 3,000 ms."]
        for n in range(1, runs + 1):
            for control in (False, True):
                marks, result = trial(exe, control)
                kind = "control, handler ignores cancellation" if control else "stop"
                text.append("")
                text.append('trace "%s %d, wl_serve returned %s"' % (kind, n, result))
                text.append("  from scenario 2 seed 0")
                if control:
                    text.append("  expect violates gone_in_time")
                for name, ident, at in marks:
                    text.append("  %s%s %d" % (name, "" if ident is None else "(%d)" % ident, at))
        open(out, "w").write("\n".join(text) + "\n")


if __name__ == "__main__":
    main()
