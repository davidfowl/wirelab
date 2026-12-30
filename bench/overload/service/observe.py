"""#444. Compare two admission policies on the same build, with fresh controlled samples."""
import argparse
from contextlib import ExitStack
from pathlib import Path
from select import select
import subprocess
from time import monotonic_ns

from spec.vigil.check import judge_text
from tests.server.overload.live.check import GET, UPLOAD, peer, reply, require

HERE = Path(__file__).resolve().parent
PROGRAM = HERE / "csharp/bin/Release/net11.0/Listener.dll"
MODEL = HERE.parents[2] / "spec/vigil/service.vigil"
PORT = 18761
SLOTS = 8
MARKS = "start, pair, offer, lane, callbacks, checked, probe, missing, grant, denied, finish"


def get(reader):
    status, closing, body = reply(reader)
    if status == 503:
        require((closing, body), (True, b""))
    else:
        require((status, body), (200, b"ok"))
    if closing:
        require(reader.read(1), b"")
    return status, int(closing)


def record(proc, mode):
    trace = [f'trace "{mode} service"', "  from scenario 1 seed 0", "  observes " + MARKS]
    origin = monotonic_ns()

    def mark(name, *values):
        trace.append(f"  {name}({', '.join(map(str, values))}) {monotonic_ns() - origin}")

    def line():
        if not select([proc.stdout], [], [], 10)[0]:
            raise TimeoutError("missing control response")
        return proc.stdout.readline().strip()

    def command(text):
        print(text, file=proc.stdin, flush=True)
        require(line(), text)

    def stats():
        print("stats", file=proc.stdin, flush=True)
        values = tuple(map(int, line().split()))
        require(len(values), 4)
        return values

    def change(before):
        return tuple(a - b for a, b in zip(stats(), before, strict=True))

    def publish(index, cpu, memory):
        mark("start", index)
        command(f"pair {cpu} {memory}")
        mark("pair", index, cpu, memory)

    require(line(), "ready")
    with ExitStack() as stack:
        # The same clients first receive a complete, reusable reply on all slots.
        lanes = [stack.enter_context(peer(PORT, GET)) for _ in range(SLOTS)]
        for _, reader in lanes:
            require(get(reader), (200, 0))
        before = stats()
        publish(1, 950, 0)
        # Offer every GET before checking the first. A mark names the lane
        # the observer read, not the order in which handlers were scheduled.
        for i, (client, _) in enumerate(lanes, 1):
            mark("offer", i)
            client.sendall(GET)
        for i, (_, reader) in enumerate(lanes, 1):
            mark("lane", i, *get(reader))
        mark("callbacks", *change(before))
        mark("checked", 1)

    for i, cpu in enumerate((600, 600, 600, 800), 1):
        before = stats()
        publish(i + 1, cpu, 0)
        with peer(PORT, GET) as (_, reader):
            status, _ = get(reader)
        started, short, long, finished = change(before)
        require((started, finished), (int(status == 200),) * 2)
        mark("probe", i, status, short, long)
        mark("checked", i + 1)

    command("missing")
    mark("missing")
    with peer(PORT, UPLOAD) as (uploader, reader):
        mark("grant", reply(reader)[0])
        before = stats()
        publish(6, 950, 950)
        with peer(PORT, GET) as (_, denied):
            status, _ = get(denied)
        mark("denied", status, change(before)[0])
        uploader.sendall(b"data")
        status, _, body = reply(reader)
        require(body, b"data")
        mark("finish", status)
        mark("checked", 6)
    return "\n".join(trace) + "\n"


def check(mode):
    with subprocess.Popen(["dotnet", PROGRAM, mode, "cheap"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as proc:
        try:
            trace = record(proc, mode)
            proc.stdin.close()
            require(proc.wait(timeout=10), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
    ok, result = judge_text(MODEL, trace, "ns")
    if mode == "paced":
        if not ok or "every property holds" not in result or "a run of the scenario" not in result:
            raise ValueError(trace + result)
    else:
        all_refused = all(f"  lane({i}, 503, 1) " in trace for i in range(1, SLOTS + 1))
        if ok or "useful:" not in result or not all_refused:
            raise ValueError(trace + result)
    if ok:
        print(result.strip())
    else:
        print("Vigil caught all eight CPU-only refusals in the adaptive control (useful)")
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    positive = check("paced")
    check("adaptive")
    if args.record:
        args.record.write_text(positive)
