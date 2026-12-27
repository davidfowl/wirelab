"""Check the delayed receive window at each idle wait on a disposable build."""
import argparse
import os
from pathlib import Path
import socket
import time

from bench.csharp.idle_buffers.build import build_probe
from bench.csharp.idle_buffers.input.check import check as split_get
from ..audit import BODY, GET, INPUT, POOL, TIMEOUT, answer, child, exchange, send
from ..buckets.audit import once


def build(work):
    root = work / "sources/late"
    tree = work / "leases"
    tree.mkdir()
    # A negative command waits for the numbered park, independent of the
    # lease count. A positive one waits for a deliberately partial line.
    probe = (INPUT / "Leases.cs.in").read_text()
    probe = once(probe, "static int rents,", 'public static string Control = "";\n    static int rents,')
    probe = once(probe, "return owned.Count == expected;",
                 "return expected < 0 ? parks >= -expected : owned.Count == expected;")
    edits = []
    for file, count in (("Wire.cs", 7), ("ResponseBuffer.cs", 4), ("LateBuffer.cs", 3)):
        source = (root / "src/csharp" / file).read_text()
        if source.count(POOL) != count:
            raise ValueError(f"review pool calls in {file}")
        traced = source.replace(POOL, "Leases")
        if file == "Wire.cs":
            for operation in ("read", "ready"):
                condition = f"if (!{operation}.IsCompleted) "
                traced = once(traced, condition + "ReleaseBuffers();",
                              condition + "{ ReleaseBuffers(); Leases.Park(); }")
            anchor = "// One instance owns the unread bytes"
            traced = once(traced, anchor, probe + "\n" + anchor)
        elif file == "LateBuffer.cs":
            # The tracker always clears the actual array, including on omit.
            traced = once(traced, "Leases.Return(Take(), clearArray: true);",
                          'Leases.Return(Take(), clearArray: Leases.Control != "omit");')
        edits.append((file, source, traced))

    # Stale tries the handed-in buffer immediately. Retry reports readiness
    # after it was returned, making Begin/Wait take a fresh span before parking.
    # Retain skips only the WouldBlock return, leaving the pre-Begin one intact.
    edits.extend([
        ("SocketWatch.cs", "window.Give(input);", """window.Give(input);
            if (Leases.Control == "stale") more = true;"""),
        ("SocketWatch.cs", "window.ReturnUnused();\n            Begin(token);", """window.ReturnUnused();
            if (into.Equals(window.Memory) && Leases.Control is "retry" or "retain") Report();
            Begin(token);"""),
        ("SocketWatch.cs", "window.ReturnUnused();\n                more = false;",
         'if (Leases.Control != "retain") window.ReturnUnused();\n                more = false;'),
    ])
    condition = "transport is NetworkStream { DataAvailable: true } or WatchedStream { DataAvailable: true }"
    edits.append(("Wire.cs", f"if ({condition})", f'if (Leases.Control != "skip" && ({condition}))'))
    # As in #157, delay the worker after cancellation until the test has
    # queued exactly one byte. Do not consume it or bypass the real retry.
    edits.extend([
        ("Wire.cs", "var retiring = waiting;", """var retiring = waiting;
            if (Leases.Control is "rescue" or "skip")
            {
                if (transport is not WatchedStream owner || input.Length != 0)
                    throw new InvalidOperationException("unexpected owner");
                Console.WriteLine("cancelled");
                using var guard = new CancellationTokenSource(TimeSpan.FromSeconds(5));
                while (!owner.DataAvailable) await Task.Delay(1, guard.Token);
            }"""),
        ("Wire.cs", "if (end == 0)\n                retiring.EndIdleRead();",
         """if (Leases.Control is "rescue" or "skip") Console.WriteLine($"retry {end}");
            if (end == 0)
                retiring.EndIdleRead();"""),
    ])
    program = tree / "Program.cs.in"
    text = (INPUT / program.name).read_text().replace("Leases.Sample", "Leases.Idle")
    program.write_text(once(text, "using var listener", """AppContext.SetSwitch("Http11.PortableSockets", bool.Parse(args[1]));
Leases.Control = args[2];
using var listener"""))
    build_probe(tree, [program], edits, root=root)


def trial(work, mode):
    portable = mode == "portable"
    # The watch starts ready. Its first empty receive takes one window.
    # Later idle reads inherit the previous window. Only the injected retry
    # needs a second span after that window has already gone back.
    cold = int(not portable)
    retry = int(mode in ("retry", "retain"))
    dll = work / "leases/publish/Probe.dll"
    with child(sorted(os.sched_getaffinity(0)), "dotnet", dll, "8", str(portable), mode) as server:
        address = ("127.0.0.1", int(answer(server)))

        def sample(park, rents, live=0, final=False):
            if not final:
                send(server, live or -park)
            row = tuple(map(int, answer(server).split()))
            expected = (live, rents, rents - live, 0, park)
            if row != expected:
                if row == (0, 1, 1, 1, 1):
                    raise ValueError("unused clear request omitted")
                if row == (1, 2, 1, 0, 1):
                    raise ValueError("retry lease held at idle")
                raise ValueError(f"{mode} observed {row}, expected {expected}")

        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            sample(1, cold + retry)
            peer.sendall(GET[:1])
            sample(1, cold + retry + 2, live=2)  # input and a partial line
            for park, data, rents in ((2, GET[1:], 3), (3, GET, 5)):
                before = int(time.time())
                peer.sendall(data)
                exchange(reader, "C#", before, False, BODY)
                sample(park, cold + park * retry + rents)
            server.stdin.close()
            sample(3, cold + 3 * retry + 5, final=True)


def rescue(work, mode):
    # A queued waiter forces retirement on the only slot. The owner sends
    # the suffix only after its real retry has reported the first byte.
    close = GET[:-2] + b"Connection: close\r\n\r\n"
    dll = work / "leases/publish/Probe.dll"
    with child(sorted(os.sched_getaffinity(0)), "dotnet", dll, "1", "False", mode) as server:
        address = ("127.0.0.1", int(answer(server)))
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            before = int(time.time())
            peer.sendall(GET)
            exchange(reader, "C#", before, False, BODY)
            # A warmup may have arrived before or after the first park.
            send(server, 0)
            live, rents, returns, omitted, _ = map(int, answer(server).split())
            if live or rents != returns or omitted:
                raise ValueError("unbalanced before retirement")
            with socket.create_connection(address, TIMEOUT) as other, other.makefile("rb") as waiting:
                other.sendall(close)
                if answer(server).strip() != "cancelled":
                    raise ValueError("expected idle cancellation")
                peer.sendall(close[:1])
                if answer(server).strip() != ("retry 1" if mode == "rescue" else "retry 0"):
                    raise ValueError("unexpected cancellation result")
                if mode == "rescue":
                    peer.sendall(close[1:])
                    exchange(reader, "C#", before, True, BODY)
                elif reader.read(1):
                    raise ValueError("expected EOF on skipped retry")
                exchange(waiting, "C#", before, True, BODY)
        server.stdin.close()
        live, taken, given, omitted, _ = map(int, answer(server).split())
        if live or taken != given or taken <= rents or omitted:
            raise ValueError("unbalanced after retirement")
    print(mode, "queued waiter and drain passed")


def check(work):
    for name in ("stock", "late"):
        split_get(work / name / "publish/Probe.dll")
    rescue(work, "rescue")
    rescue(work, "skip")
    for mode in ("ordinary", "stale", "retry", "portable"):
        trial(work, mode)
        print(mode, "cold, partial, both idle waits and drain passed")
    for mode, expected in (("omit", "unused clear request omitted"), ("retain", "retry lease held at idle")):
        try:
            trial(work, mode)
        except ValueError as error:
            if str(error) != expected:
                raise
            print("Caught:", expected)
        else:
            raise RuntimeError(f"{mode} escaped")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("reply checks require assertions")
    (build if args.build else check)(args.work.resolve())
