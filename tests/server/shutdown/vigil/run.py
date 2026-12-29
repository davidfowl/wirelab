"""Run the shutdown scenario against one server and write its marks as a Vigil trace.

Usage, from the repository root (for rattle,
after `bazel build :shutdown_marks` in src/rattle):
    python3 tests/server/shutdown/vigil/run.py OUT.trace c17|blood|csharp|rattle [runs]

The recorded scenarios in vigil/models/shutdown.vigil share a
1,000 ms grace, stop at 300 ms, one request that can finish, one that cannot
and one that comes late. Each run is followed by a control whose handler
ignores cancellation, which must miss the stop budget.
"""
import filecmp, os, shutil, socket, subprocess, sys, tempfile, threading, time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
GRACE_MS = 1000
STOP_AT = 0.300
CLIENTS = [(1, 0.100, 600), (2, 0.200, 3000), (3, 0.500, 50)]  # id, when, work in ms
PATIENCE = 5.0  # the scenario's patience
# Choose from the host contract before seeing any marks.
SCENARIO = {"c17": 2, "blood": 5, "rattle": 3, "csharp": 4}
OBSERVES = "  observes asked, started, answered, told, cut, stop_began, stopped"


HERE = os.path.dirname(os.path.abspath(__file__))


def build_c17(directory):
    exe, c = os.path.join(directory, "host"), os.path.join(ROOT, "src", "c")
    subprocess.check_call([os.path.join(c, "build-host.sh"), os.path.join(HERE, "host.c"), exe])
    return [exe, "GRACE"]


def build_blood(directory):
    exe = os.path.join(directory, "host")
    subprocess.check_call(["blood", "build", "-o", exe], cwd=os.path.join(HERE, "blood"), stdout=subprocess.DEVNULL)
    # This host binds a port the driver chooses.
    return [exe, "GRACE", "PORT"]


def build_csharp(directory):
    project = os.path.join(HERE, "csharp")
    subprocess.check_call(["dotnet", "build", project, "-c", "Release", "-o", directory, "--nologo", "-v", "q"],
                          stdout=subprocess.DEVNULL)
    return ["dotnet", os.path.join(directory, "Host.dll"), "GRACE", "PORT"]


def build_rattle(directory):
    # The native build, contracts included. Bazel builds it, not this script.
    built = os.path.join(ROOT, "src", "rattle", "bazel-bin", "shutdown_marks")
    exe = os.path.join(directory, "host")
    shutil.copy(built, exe)
    if not filecmp.cmp(built, built + ".verdict", shallow=False):
        sys.exit("shutdown_marks is not the binary that passed its checks")
    return [exe, "GRACE", "PORT"]


BUILD = {"c17": build_c17, "blood": build_blood, "csharp": build_csharp, "rattle": build_rattle}
TITLE = {"c17": "the C17 listener", "blood": "the Blood library", "csharp": "the C# library on .NET 11",
         "rattle": "the Rattle library, native Bazel build,"}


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
    args = [str(GRACE_MS) if part == "GRACE" else part for part in exe] + (["ignore-cancel"] if control else [])
    if "PORT" in args:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            args[args.index("PORT")] = str(probe.getsockname()[1])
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
    code = host.wait()
    for t in threads:
        t.join()
    if code:
        raise subprocess.CalledProcessError(code, args)
    result = None
    for line in lines:
        if line.startswith("result"):
            result = line.split()[1]
        elif line:
            name, at = line.split()
            marks.append((name, None, int(at)))
    marks.sort(key=lambda m: m[2])
    return marks, result


def record(out, server, runs):
    with tempfile.TemporaryDirectory() as directory:
        exe = BUILD[server](directory)
        notice = "watch_cut" if server == "blood" else "cut"
        text = ["-- Marks of vigil/models/shutdown.vigil recorded from %s by" % TITLE[server],
                "-- tests/server/shutdown/vigil/run.py. Times are ns on CLOCK_MONOTONIC.",
                f"-- Server marks: started, {notice}, stop_began, stopped. Client marks: asked,",
                "-- answered (a 200), told (any other reply, or the connection closed or refused).",
                "-- The control's handler ignores cancellation for 3,000 ms."]
        for n in range(1, runs + 1):
            for control in (False, True):
                marks, result = trial(exe, control)
                kind = "control, handler ignores cancellation" if control else "stop"
                text.append("")
                text.append('trace "%s %d, the listener returned %s"' % (kind, n, result))
                text.append(f"  from scenario {SCENARIO[server]} seed 0")
                text.append(OBSERVES.replace("cut", notice))
                if control:
                    text.append("  expect violates gone_in_time, conformance")
                for name, ident, at in marks:
                    text.append("  %s%s %d" % (name, "" if ident is None else "(%d)" % ident, at))
        open(out, "w").write("\n".join(text) + "\n")


if __name__ == "__main__":
    record(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 5)
