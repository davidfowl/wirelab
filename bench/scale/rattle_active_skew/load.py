"""Select a fixed subset of warmed HTTP peers, leaving the others open."""
from hashlib import sha256
import json
import select
import subprocess
from time import monotonic

from bench.scale.active import run
from bench.scale.rattle_watches.trial import require

OPEN = 1000
HOT = 100
WAVES = run.WAVES
DRIVER = "1c55da504375737214d3c688dc53466a2a9a384b4d2aa7d455027168b20c0fd0"
PILOT = "a405c60e7a8de75419c78b8a67f61efcaa5472e539dde371e0747155e25be35b"


def select_indices(owners, count, shape):
    """Take the same deterministic stride through client indices for every arm."""
    require(len(owners) == OPEN and shape in ("single", "spread"), "shape")
    order = [(317*i + 73) % OPEN for i in range(OPEN)]
    if count == 0:
        require(owners == "-" * OPEN, "unexpected ownership")
        return order[:HOT]
    require(count in (1, 2, 4, 8) and set(owners) == set(map(str, range(count))), "missing room")
    require(all(owners.count(str(i)) <= 1024//count for i in range(count)), "occupied slots")
    if shape == "single":
        # Prefer the room with the most established peers, then the lowest index.
        targets = [0]*count
        targets[max(range(count), key=lambda i: owners.count(str(i)))] = HOT
    else:
        targets = [HOT//count + int(i < HOT%count) for i in range(count)]
    chosen = []
    for i in order:
        room = int(owners[i])
        if targets[room]:
            targets[room] -= 1
            chosen.append(i)
    require(len(chosen) == HOT and len(set(chosen)) == HOT, "insufficient registrations")
    return chosen


def read_line(client, expected=None, timeout=30):
    require(select.select([client.stdout], [], [], timeout)[0], "driver timeout")
    line = client.stdout.readline()
    require(line and (expected is None or line == expected), "driver phase")
    return line


def measure(proc, driver, port, count, shape, observe):
    """observe(process id, server port, client ports) returns one room per peer."""
    run.store(port, bytes(range(3)))
    pids = run.processes(proc.pid)
    require(len(pids) == 1 and pids[0] == proc.pid, "server process")
    clock = run.process_clock(proc.pid)
    idle = run.resident(pids)
    with subprocess.Popen([driver, str(port), str(OPEN), str(WAVES)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, bufsize=0) as client:
        try:
            ports = json.loads(read_line(client))
            require(len(ports) == len(set(ports)) == OPEN and all(
                type(x) is int and 0 < x < 65536 for x in ports), "warm sockets")
            owners = observe(proc.pid, port, ports)
            selected = select_indices(owners, count, shape)
            client.stdin.write(json.dumps(selected).encode() + b"\n")
            read_line(client, b"ready\n")
            warm = run.resident(pids)
            samples = []
            start = monotonic()
            before = clock()
            client.stdin.write(b"go\n")
            while not select.select([client.stdout], [], [], run.SAMPLE_SECONDS)[0]:
                require(monotonic() - start < 90, "trial timeout")
                samples.append(run.resident(pids))
            read_line(client, b"done\n")
            cpu = clock() - before
            end = run.resident(pids)
            trace = json.loads(read_line(client))
            after = observe(proc.pid, port, ports)
            require(after == owners, "ownership changed")
            client.stdin.write(b"reuse\n")
            read_line(client, f"{OPEN}\n".encode())
            client.stdin.close()
            require(client.wait(timeout=5) == 0 and proc.poll() is None, "process exit")
            require(run.processes(proc.pid) == pids, "changed processes")
        finally:
            if client.poll() is None:
                client.kill()
                client.wait()
    result = dict(status="ok", cpu_ns=cpu, idle_kib=idle, warm_kib=warm, samples_kib=samples,
                  end_kib=end, **run.summarize(trace, HOT, WAVES))
    return dict(owners=owners, end_map=sha256(after.encode()).hexdigest(),
                selected=selected, reused=OPEN, result=result)
