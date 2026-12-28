"""Count actual array lengths across GETs separated by a confirmed idle wait."""
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import time

from bench.deployment.heap.sustained.buckets import audit
from bench.library import exchange
from ..edit import PIN, apply

once = audit.once
SIZES = (3, 179, 180, 435, 436, 947, 948, 1024, 1970, 1971, 4018, 4019, 8114, 8115)


def build(root, arm):
    paths = ["src/csharp", "examples/csharp", "global.json", "Directory.Build.props"]
    archive = subprocess.check_output(["git", "archive", PIN, *paths])
    subprocess.run(["tar", "-x"], cwd=root, input=archive, check=True)
    source = root / "src/csharp"
    for name, expected in (("Wire.cs", 7), ("ResponseBuffer.cs", 4)):
        path = source / name
        text = path.read_text()
        if text.count(audit.POOL) != expected:
            raise ValueError(f"review pool calls in {name}")
        path.write_text(text.replace(audit.POOL, "Leases"))
    writer = source / "ResponseBuffer.cs"
    # Only the return immediately after the head copy. The tracker always
    # clears the actual array, including when the request to clear is absent.
    old = "storage.AsSpan(0, Count).CopyTo(next);"
    call = "Leases.Return(storage, clearArray: true);"
    site = old + "\n                    " + call
    writer.write_text(once(writer.read_text(), site, site.replace(
        "clearArray: true", 'clearArray: Leases.Control != "growth"')))
    wire = source / "Wire.cs"
    text = once(wire.read_text(), "Leases.Return(input, clearArray: true);",
                'Leases.Return(input, clearArray: Leases.Control != "omit");')
    text = once(text, "if (!ready.IsCompleted) ReleaseBuffers();",
                "if (!ready.IsCompleted) { ReleaseBuffers(); Leases.Park(transport is WatchedStream); }")
    anchor = "// One instance owns the unread bytes"
    wire.write_text(once(text, anchor, audit.tracker() + "\n" + anchor))
    if arm == "combined":
        apply(root)  # Copy the instrumented wait into Session too.
    program = root / "Program.cs.in"
    text = (audit.INPUT / program.name).read_text().replace("Leases.Sample", "Leases.AtPark")
    text = once(text, "new byte[] { 0, 1, 2 }",
                "Enumerable.Range(0, int.Parse(args[3])).Select(i => (byte)i).ToArray()")
    program.write_text(once(text, "using var listener", """AppContext.SetSwitch("Http11.PortableSockets", bool.Parse(args[1]));
Leases.Control = args[2];
using var listener"""))
    audit.build_probe(root / arm, [program], [], root=root)


def check(root, arm, portable, size, control="normal"):
    command = ("dotnet", root / arm / "publish/Probe.dll", "8", str(portable), control, str(size))
    with audit.child(sorted(os.sched_getaffinity(0)), *command) as proc:
        def sample(park):
            audit.send(proc, park)
            parks, watched, held, rents, returns, omitted, *sizes = map(int, audit.answer(proc).split())
            if (parks, watched) != (park, 0 if portable else park):
                raise ValueError("wrong transport or idle wait")
            if omitted:
                raise ValueError("clear request omitted")
            if held or rents != returns:
                raise ValueError("outstanding lease")
            return sizes, [parks, watched, held, rents, returns, omitted, *sizes]

        address = ("127.0.0.1", int(audit.answer(proc)))
        payload = bytes(i % 256 for i in range(size))
        with socket.create_connection(address, audit.TIMEOUT) as peer, peer.makefile("rb") as reader:
            before, counters = sample(1)
            if any(before):
                raise ValueError("unexpected initial rent")
            for index in (1, 2):
                start = int(time.time())
                peer.sendall(audit.GET)
                exchange(reader, "C#", start, False, payload)
                after, last = sample(index + 1)
                a, b, c, d = [x-y for x, y in zip(after, before, strict=True)]
                if a != b or c != d or min(a, c) <= 0:
                    raise ValueError("unbalanced lease bytes")
                print(arm, "portable" if portable else "watch", size, index, last[3] - counters[3], a, b, c, d, a + c)
                counters = last
                before = after
            proc.stdin.close()
            if list(map(int, audit.answer(proc).split())) != last:
                raise ValueError("lease activity on shutdown")


def main():
    if not __debug__:
        raise RuntimeError("enable assertions")
    print("build transport body-B GET rents input-in input-out output-in output-out total-rented-B")
    for arm in ("stock", "combined"):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            build(root, arm)
            for portable in (False, True):
                for size in SIZES:
                    check(root, arm, portable, size)
                controls = [("omit", 3)]
                if arm == "combined":
                    controls.append(("growth", 1024))
                for control, size in controls:
                    try:
                        check(root, arm, portable, size, control)
                    except ValueError as error:
                        if str(error) != "clear request omitted":
                            raise
                    else:
                        raise ValueError("missed absent clear")
    print("Caught four input clear omissions and two growth clear omissions")


if __name__ == "__main__":
    main()
