"""Run with tools/netns.py. Record only acknowledged samples and observed replies."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import select
import shutil
import socket
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
VIGIL = ROOT / "vigil/bin/vigil"
MODEL = ROOT / "spec/vigil/overload_listener.vigil"
GET = b"GET / HTTP/1.1\r\nHost: test\r\n\r\n"
UPLOAD = b"POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 4\r\nExpect: 100-continue\r\n\r\n"
PULL = UPLOAD.replace(b"POST / ", b"POST /pull ")
UPGRADE = b"GET / HTTP/1.1\r\nHost: test\r\nConnection: upgrade\r\nUpgrade: chat\r\n\r\n"
CONNECT = b"CONNECT example.org:443 HTTP/1.1\r\nHost: example.org:443\r\n\r\n"


def require(actual, expected):
    if actual != expected:
        raise ValueError(f"expected {expected!r}, got {actual!r}")


@contextmanager
def host(program):
    with subprocess.Popen(program, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as process:
        def line():
            if not select.select([process.stdout], [], [], 20)[0]:
                raise TimeoutError("host did not acknowledge command")
            return process.stdout.readline().strip()

        def command(message):
            print(message, file=process.stdin, flush=True)
            result = line()
            if message == "stats":
                return tuple(map(int, result.split()))
            require(result, message)

        try:
            ordinary, handoff = map(int, line().split())
            yield ordinary, handoff, command
            process.stdin.close()
            require(process.wait(timeout=10), 0)
        finally:
            if process.poll() is None:
                process.kill()


@contextmanager
def peer(port, request):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client, client.makefile("rb") as reader:
        client.sendall(request)
        yield client, reader


def reply(reader):
    # Read the first response, even a 100. Higher-level clients can skip it.
    status = reader.readline().split()
    if len(status) < 2 or status[0] != b"HTTP/1.1":
        raise ValueError(status)
    fields = {}
    while (line := reader.readline()) != b"\r\n":
        name, value = line.split(b":", 1)
        fields[name.lower()] = value.strip().lower()
    length = int(fields.get(b"content-length", 0))
    body = reader.read(length)
    require(len(body), length)
    return int(status[1]), fields.get(b"connection") == b"close", body


def first(port, request):
    with peer(port, request) as (_, reader):
        status, close, _ = reply(reader)
        if status == 503:
            require((close, reader.read(1)), (True, b""))
        return status


def record(port, command, label):
    marks = []

    def mark(name, *values):
        marks.append(f"  {name}({', '.join(map(str, values))}) {len(marks)}")

    with peer(port, UPLOAD) as (client, reader):
        mark("grant", reply(reader)[0])
        command("pair 0 950")
        mark("peak", 0, 950)
        mark("attempt", first(port, UPLOAD))
        client.sendall(b"data")
        status, _, body = reply(reader)
        mark("finish", status)
        require(body, b"data")
    for i in range(1, 4):
        command("pair 600 0")
        mark("cool", i, 600)
        if i == 1:
            for j in range(1, 4):
                mark("probe", j, first(port, GET))
    mark("recovered", first(port, GET))
    command("pair 800 0")
    mark("drain", 800, 0)
    with peer(port, GET + GET) as (_, reader):
        status, close, body = reply(reader)
        require(body, b"ok")
        mark("reply", status)
        mark("closing", int(close))
        mark("eof", int(reader.read(1) == b""))
    return f'trace "{label} pressure"\n  from scenario 1 seed 0\n' + "\n".join(marks) + "\n"


def judge(trace, changed):
    with tempfile.NamedTemporaryFile("w", suffix=".trace") as file:
        file.write(trace)
        file.flush()
        result = subprocess.run([VIGIL, "judge", MODEL, file.name, "--unit", "ms"],
                                capture_output=True, text=True, timeout=30)
    output = result.stdout + result.stderr
    if changed:
        if not result.returncode or "violates closed" not in output or "eof(0)" not in trace:
            raise ValueError(trace + output)
    elif result.returncode or "every property holds" not in output:
        raise ValueError(trace + output)
    if changed:
        print("Vigil caught the altered listener serving a pipelined successor")
    else:
        print(output.strip())


def limits(port, command):
    command("missing")
    with peer(port, UPLOAD) as (one, a), peer(port, UPLOAD) as (two, b):
        require((reply(a)[0], reply(b)[0]), (100, 100))
        require(command("stats")[0], 0)
        command("pair 950 0")
        command("advance 1999")
        require(first(port, GET), 503)
        command("advance 1")
        require(first(port, GET), 200)
        require(first(port, UPLOAD), 503)  # Still no body budget at expiry.
        for client, reader in [(one, a), (two, b)]:
            client.sendall(b"sent")
            require(reply(reader), (200, False, b"sent"))

    command("pair 950 0")
    command("pair 0 600")
    command("advance 2000")
    command("pair 601 0")  # No reader saw the gap. Publisher still resets.
    require(first(port, GET), 200)
    command("pair 950 0")
    command("pair 0 1001")
    require(first(port, GET), 200)


def recovery(port, command):
    # A check after just one cool pair and after all three would miss a
    # publisher accidentally configured to reopen on the second interval.
    command("pair 950 0")
    for memory, expected in [(600, 503), (600, 503), (601, 503),
                             (600, 503), (600, 503), (600, 200)]:
        command(f"pair 0 {memory}")
        require(first(port, GET), expected)


def precedence(port, command):
    command("pair 950 0")
    remaining, calls, rejected = command("stats")
    require(remaining, 8)
    for request in (PULL, UPLOAD):
        require(first(port, request), 503)
    require(command("stats"), (8, calls, rejected + 2))
    require(first(port, UPLOAD.replace(b"Length: 4", b"Length: 5")), 413)
    for request in (GET, UPLOAD):
        require(first(port, request.replace(b" / ", b" /missing ")), 404)
    command("missing")
    with peer(port, PULL) as (client, reader):
        require(reply(reader)[0], 100)
        command("pair 0 950")
        client.sendall(b"body")
        require(reply(reader)[0], 200)
        client.sendall(GET)
        require(reply(reader)[:2], (503, True))

    command("missing")
    command("pair 800 0")
    with peer(port, UPLOAD) as (client, reader):
        require(reply(reader)[0], 100)
        command("missing")
        client.sendall(b"data" + GET)
        require(reply(reader), (200, True, b"data"))
        require(reader.read(1), b"")


def switches(port, command):
    for request, status in ((UPGRADE, 101), (CONNECT, 200)):
        command("missing")
        with peer(port, request) as (client, reader):
            require(reply(reader)[0], status)
            command("pair 0 800")
            require(first(port, request), 503)
            command("pair 950 0")
            require(first(port, request), 503)
            client.sendall(b"x")
            require(reader.read(1), b"x")


def parked(port, command):
    # Blood has one worker here. A separate completed GET proves that an
    # unfinished upload gave it up. No guessed sleep to force a park.
    command("pair 950 0")
    require(first(port, UPLOAD.replace(b"Length: 4", b"Length: 5")), 413)
    for request in (GET, UPLOAD):
        require(first(port, request.replace(b" / ", b" /missing ")), 404)
    command("pair 0 600")
    time.sleep(3.1)
    command("pair 601 0")  # A new publisher reading sees the gap before any GET.
    require(first(port, GET), 200)
    empty = b"POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 0\r\n\r\n"
    with peer(port, UPLOAD) as (one, a), peer(port, UPLOAD) as (two, b):
        require((reply(a)[0], reply(b)[0]), (100, 100))
        require(first(port, GET), 200)
        require(command("stats"), (0,))
        require(first(port, empty), 503)  # No bytes needed, both slots taken.
        command("pair 950 0")
        require(first(port, GET), 503)
        time.sleep(3.1)  # The host expires a pair at 3,000 monotonic ms.
        require(first(port, GET), 200)
        require(first(port, UPLOAD), 503)
        require(command("stats"), (0,))
        for client, reader, free in [(one, a, 4), (two, b, 8)]:
            client.sendall(b"sent")
            require(reply(reader), (200, False, b"sent"))
            require(first(port, GET), 200)
            require(command("stats"), (free,))

    for request in (UPLOAD, PULL):
        command("missing")
        command("pair 800 0")
        with peer(port, request) as (client, reader):
            require(reply(reader)[0], 100)
            require(first(port, GET), 200)
            command("missing")
            client.sendall(b"d")
            require(first(port, GET), 200)
            command("pair 950 0")
            client.sendall(b"a")
            require(first(port, GET), 503)
            command("missing")
            client.sendall(b"ta" + GET)
            require(reply(reader), (200, True, b"data"))
            require(reader.read(1), b"")

    with peer(port, PULL) as (client, reader):
        require(reply(reader)[0], 100)
        require(first(port, GET), 200)
        require(command("stats"), (8,))
        require(first(port, empty.replace(b" / ", b" /pull ")), 503)
        command("pair 950 0")
        require(first(port, UPLOAD), 503)
        client.sendall(b"data")
        require(reply(reader), (200, False, b"data"))
        client.sendall(GET)
        require(reply(reader)[:2], (503, True))
    command("missing")
    with peer(port, PULL) as (client, reader):
        require(reply(reader)[0], 100)
        client.sendall(b"more")
        require(reply(reader)[::2], (200, b"more"))
    require(first(port, GET), 200)
    require(command("stats"), (8,))


def handed_over(port, command):
    # A Rattle worker lets a slow upload go after 100 ms, so each byte here can
    # meet another worker. The decision goes along, whichever way readings turn.
    for path in (b" /", b" /pieces"):
        for before, after, close in (("pair 800 0", "missing", True), ("missing", "pair 950 0", False)):
            command("missing")
            command(before)
            with peer(port, UPLOAD.replace(b" /", path, 1)) as (client, reader):
                require(reply(reader)[0], 100)
                command(after)
                for byte in (b"d", b"a", b"t"):
                    time.sleep(0.25)
                    client.sendall(byte)
                time.sleep(0.25)
                client.sendall(b"a" + GET)
                require(reply(reader)[:2], (200, close))
                if close:
                    require(reader.read(1), b"")
                else:
                    require(reply(reader)[:2], (503, True))


def rattle_control(folder, point="let close = close || draining;", changed=""):
    # Built with rustc. The ordinary host comes from the native compiler.
    folder = folder / "rattle"
    for part in ("src", "checks"):
        shutil.copytree(ROOT / "src/rattle" / part, folder / part, dirs_exist_ok=True)
    library = folder / "src/lib.rs"
    code = library.read_text()
    require(code.count(point), 1)
    library.write_text(code.replace(point, changed))
    rustc = ["rustc", "--edition=2024", "--cap-lints=allow", "-O"]
    for command in (rustc + ["--crate-type=rlib", "--crate-name=http11", "src/lib.rs"],
                    rustc + ["--extern=http11=libhttp11.rlib", "checks/handler.rs"]):
        subprocess.run(command, cwd=folder, timeout=400, check=True)
    return [folder / "handler", "--pressure", "graceful"]


def check_rattle(program):
    # The graceful listener is the ordinary case of main.
    for kind in ("ordinary", "hosted"):
        with host([program, "--pressure", kind]) as (port, handoff, command):
            judge(record(port, command, "Rattle"), False)
            for check in (recovery, limits, precedence, handed_over):
                check(port, command)
            switches(handoff, command)
        print("Rattle", kind, "listener passed", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        changed = rattle_control(Path(tmp), "is_some_and(|it| it.draining)", "is_some_and(|_| false)")
        with host(changed) as (port, _, command):
            try:
                handed_over(port, command)
            except ValueError as error:
                require(str(error), "expected (200, True), got (200, False)")
            else:
                raise ValueError("a build that forgets the decision passed")
    print("Caught a resumed upload that forgot its decision")


def blood_control(folder):
    project = HERE.relative_to(ROOT) / "blood"
    for source in (Path("src/blood"), project):
        shutil.copytree(ROOT / source, folder / source,
                        ignore=shutil.ignore_patterns(".blood", "wire", "listener"))
    (folder / "workspace.blood").write_text(f'Workspace {{ members: ["src/blood", "{project}"] }}\n')
    server = folder / "src/blood/application.blood"
    code = server.read_text()
    point = "if drain { req.close = true }"
    require(code.count(point), 1)
    server.write_text(code.replace(point, ""))
    subprocess.run(["blood", "build", "-o", "listener"], cwd=folder / project, timeout=300, check=True)
    return [folder / project / "listener"]


def csharp_control(folder):
    # Change only the running listener. The isolated decision still agrees with Lean.
    for source in (ROOT / "src/csharp", HERE / "csharp"):
        shutil.copytree(source, folder / source.relative_to(ROOT), ignore=shutil.ignore_patterns("bin", "obj"))
    for name in ("global.json", "Directory.Build.props"):
        shutil.copy(ROOT / name, folder)
    server = folder / "src/csharp/Server.cs"
    code = server.read_text()
    point = "if (decision == AdmissionMode.Drain) close = true;"
    require(code.count(point), 1)
    server.write_text(code.replace(point, ""))
    project = folder / HERE.relative_to(ROOT) / "csharp"
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=project, timeout=240, check=True)
    return ["dotnet", project / "bin/Release/net11.0/Listener.dll"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path, help="save the checked trace")
    parser.add_argument("--server", choices=["csharp", "blood", "rattle"], default="csharp")
    args = parser.parse_args()
    if args.server == "blood":
        label, program, control = "Blood", [HERE / "blood/bin/listener"], blood_control
    elif args.server == "rattle":
        program = ROOT / "src/rattle/bazel-bin/handler_checks"
        check_rattle(program)
        label, program, control = "Rattle", [program, "--pressure", "graceful"], rattle_control
    else:
        label, program, control = "C#", ["dotnet", HERE / "csharp/bin/Release/net11.0/Listener.dll"], csharp_control
    with host(program) as (port, handoff, command):
        trace = record(port, command, label)
        judge(trace, False)
        recovery(port, command)
        if args.server == "blood":
            parked(port, command)
        else:
            limits(port, command)
            precedence(port, command)
        if args.server == "rattle":
            handed_over(port, command)
        switches(handoff, command)
    print(label, "listener passed")
    with tempfile.TemporaryDirectory() as tmp:
        with host(control(Path(tmp))) as (port, _, command):
            changed = record(port, command, label)
            require(changed, trace.replace("closing(1)", "closing(0)").replace("eof(1)", "eof(0)"))
            judge(changed, True)
    if args.record:
        args.record.write_text(trace)


if __name__ == "__main__":
    main()
