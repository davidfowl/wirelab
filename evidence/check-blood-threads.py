"""Check that Blood refuses more workers than its runtime can run.

Each worker needs a runtime thread. Lower the real process limit, ask for the
last worker count that fits and the first that does not, then change the rule
in two ways. Linux only.

The kernel counts every thread this user already runs against that limit. With
64 of them elsewhere the runtime gets none of its own and the check used to
wait forever. A user namespace has its own count, so we run in a new one. Root
has no such limit, and in a namespace it could not read other users' files."""
import os
from pathlib import Path
import resource
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library.outcomes import free_port

NAMESPACE = ["unshare", "--user", "--map-current-user"]
if os.geteuid() != 0 and "WIRELAB_OWN_THREADS" not in os.environ and shutil.which("unshare") \
        and subprocess.run([*NAMESPACE, "true"], capture_output=True).returncode == 0:
    os.environ["WIRELAB_OWN_THREADS"] = "1"
    os.execvp("unshare", [*NAMESPACE, sys.executable, "-u", *sys.argv])

FILE = "src/blood/listener.blood"
RULE = "workers > limit - (limit + 3) / 4 {"
CHANGES = {
    "accept any count": ("workers > limit && limit == 0 {", "10 workers started, expected a refusal"),
    "leave the host no threads": ("workers > limit {", "10 workers started, expected a refusal"),
}
# The runtime takes a quarter of the process limit and keeps two threads.
# That leaves 14 and 48. The listener leaves a quarter of those to the host.
# One of the rest keeps the quiet connections.
LIMITS = {64: 9, 200: 35}
LONG = 60000


def start(command, processes):
    def lower():
        resource.setrlimit(resource.RLIMIT_NPROC, (processes, resource.getrlimit(resource.RLIMIT_NPROC)[1]))
    return subprocess.Popen(list(map(str, command)), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, preexec_fn=lower)


# Every connection stays open, so each needs a worker of its own.
def together(port, count):
    peers = []
    try:
        for i in range(count):
            peers.append(peer := socket.create_connection(("127.0.0.1", port), 5))
            peer.sendall(b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")
            try:
                peer.recv(1024)
            except TimeoutError:
                raise AssertionError(f"served {i} of {count} connections at once") from None
    finally:
        for peer in peers:
            peer.close()


def graceful(checks, processes, workers, fits):
    port = free_port()
    child = start([checks, "--outcomes", port, workers, 2000, 0, LONG, LONG, LONG, LONG, 4], processes)
    try:
        if not select.select([child.stdout], [], [], 20)[0]:
            raise RuntimeError(f"{workers} workers neither started nor refused. Does this user already run {processes} threads?")
        ready = child.stdout.readline().strip() == "ready"
        if ready != fits:
            raise AssertionError(f"{workers} workers " + ("started, expected a refusal" if ready else "were refused"))
        if fits:
            together(port, workers)
        child.stdin.write("stop\n")
        child.stdin.flush()
        # The host needs a thread of its own to act on this.
        output, _ = child.communicate(timeout=10)
        if fits and "stopped Drained" not in output:
            raise AssertionError(f"{workers} workers did not drain: {output}")
    finally:
        child.kill()
        child.communicate()


# The plain listener here uses the default of eight workers.
def plain(checks, processes, fits):
    port = free_port()
    child = start([checks, port], processes)
    try:
        if not fits:
            _, error = child.communicate(timeout=10)
            if child.returncode == 0 or "workers" not in error:
                raise AssertionError(f"unclear refusal, exit {child.returncode}: {error}")
            return
        for _ in range(200):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except ConnectionError:
                time.sleep(.01)
        together(port, 8)
    finally:
        child.kill()
        child.communicate()


def schedules(root):
    checks = root / "tests/library/blood"
    build = subprocess.run(["blood", "build", "-o", "checks"], cwd=checks, text=True, capture_output=True, timeout=300)
    if build.returncode:
        raise RuntimeError(build.stdout + build.stderr)
    try:
        for processes, limit in LIMITS.items():
            graceful(checks / "checks", processes, limit, True)
            graceful(checks / "checks", processes, limit + 1, False)
        plain(checks / "checks", 56, True)
        plain(checks / "checks", 52, False)
    except AssertionError as error:
        return str(error)


with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp) / "http11"
    for part in ("src/blood", "tests/library/blood"):
        shutil.copytree(ROOT / part, copy / part)
    (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    if error := schedules(copy):
        raise RuntimeError(error)
    print("6 thread limit schedules passed")
    source = (copy / FILE).read_text()
    if source.count(RULE) != 1:
        raise RuntimeError("cannot find the rule")
    for name, (new, message) in CHANGES.items():
        (copy / FILE).write_text(source.replace(RULE, new))
        error = schedules(copy)
        if error is None or message not in error:
            raise RuntimeError(f"not caught: {name}: {error}")
        print("caught:", name)
