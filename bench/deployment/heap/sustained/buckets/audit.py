"""Count actual buffer lengths rented and returned between idle waits (#296)."""
import argparse
import os
from pathlib import Path
import socket
import time

from bench.csharp.idle_buffers.build import build_probe
from bench.csharp.idle_buffers.capacity.run import child, send
from bench.csharp.idle_buffers.input.check import BODY, GET
from bench.csharp.idle_buffers.run import TIMEOUT, answer
from bench.library import exchange
from ..audit import INPUT, POOL
from .build import ARMS


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"review instrumentation at {old}")
    return text.replace(old, new)


def tracker():
    # Extend the existing identity checker. Count the length the pool
    # actually supplied, independently of the requested minimum.
    code = (INPUT / "Leases.cs.in").read_text()
    code = once(code, "static int rents,", """static long inputIn, inputOut, outputIn, outputOut;
    static int watched;
    public static string Control = "";
    static int rents,""")
    for signature, point, suffix in (("Rent(int size", "rents++;", "In"),
                                     ("Return(byte[] buffer, bool clearArray", "returns++;", "Out")):
        code = once(code, signature + ")", signature + ', [CallerFilePath] string file = "")')
        code = once(code, point, point + f"""
            if (file.EndsWith("ResponseBuffer.cs")) output{suffix} += buffer.Length;
            else input{suffix} += buffer.Length;""")
    code = once(code, "internal static void Park()", "internal static void Park(bool linux)")
    code = once(code, "lock (owned) parks++;", """lock (owned) { parks++; if (linux) watched++; }""")
    return once(code, "public static string Idle(int expected)", """
    public static string AtPark(int target)
    {
        if (!SpinWait.SpinUntil(() => { lock (owned) return parks >= target; }, TimeSpan.FromSeconds(5)))
            throw new InvalidOperationException("no idle wait");
        lock (owned) return $"{parks} {watched} {owned.Count} {rents} {returns} {missingClear} " +
                           $"{inputIn} {inputOut} {outputIn} {outputOut}";
    }

    public static string Idle(int expected)""")


def build(work, name):
    root = work / "sources" / name
    changes = []
    for file, count in zip(("Wire.cs", "ResponseBuffer.cs"), (7, 4) if name == "stock" else (9, 5)):
        source = (root / "src/csharp" / file).read_text()
        if source.count(POOL) != count:
            raise ValueError(f"review pool calls in {file}")
        modified = source.replace(POOL, "Leases")
        if file == "Wire.cs":
            # The tracker always clears the actual array, even for this control.
            modified = once(modified, "Leases.Return(input, clearArray: true);",
                            'Leases.Return(input, clearArray: Leases.Control != "omit");')
            modified = once(modified, "if (!ready.IsCompleted) ReleaseBuffers();", """if (!ready.IsCompleted)
                {
                    if (Leases.Control != "retain") ReleaseBuffers();
                    Leases.Park(transport is WatchedStream);
                }""")
            anchor = "// One instance owns the unread bytes"
            modified = once(modified, anchor, tracker() + "\n" + anchor)
        changes.append((file, source, modified))
    directory = work / "audit" / name
    directory.mkdir(parents=True, exist_ok=True)
    program = directory / "Program.cs.in"
    text = (INPUT / program.name).read_text().replace("Leases.Sample", "Leases.AtPark")
    program.write_text(once(text, "using var listener", """AppContext.SetSwitch("Http11.PortableSockets", bool.Parse(args[1]));
Leases.Control = args[2];
using var listener"""))
    build_probe(directory, [program], changes, root=root)


def trial(work, name, portable, control="normal"):
    dll = work / "audit" / name / "publish/Probe.dll"
    with child(sorted(os.sched_getaffinity(0)), "dotnet", dll, "8", str(portable), control) as server:
        address = ("127.0.0.1", int(answer(server)))

        def sample(park, final=False):
            if not final:
                send(server, park)
            parks, watched, *values = map(int, answer(server).split())
            if parks != park or watched != (0 if portable else parks):
                raise ValueError("wrong idle wait or transport")
            return values

        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            rows = [sample(1)]
            # Hold back the next request until the worker has actually parked.
            # A longer field can exercise growth and line splitting. TCP cuts
            # and pool bucket sizes may vary, so only check the lease balance.
            padded = GET[:-2] + b"X-Pad: " + b"x" * 1024 + b"\r\n\r\n"
            requests = (GET, GET, GET, padded) if control == "normal" else (GET,)
            for data in requests:
                before = int(time.time())
                peer.sendall(data)
                exchange(reader, "C#", before, False, BODY)
                rows.append(sample(len(rows) + 1))
            server.stdin.close()
            final = sample(len(rows), final=True)

    if any(rows[0]):
        raise ValueError("unexpected lease on first idle wait")
    if final[0] or final[1] != final[2]:
        raise ValueError("unbalanced shutdown")
    mode = "portable" if portable else "watch"
    for i, (prior, row) in enumerate(zip(rows, rows[1:])):
        live, rented, returned, omitted, read_in, read_out, write_in, write_out = row
        if omitted:
            raise ValueError("clear request omitted")
        if live or rented != returned:
            raise ValueError("lease held at idle")
        if read_in != read_out or write_in != write_out:
            raise ValueError("unbalanced bytes")
        request, response = read_in - prior[4], write_in - prior[6]
        if min(request, response) <= 0:
            raise ValueError("missing input or response rent")
        stage = ("warmup", "warm1", "warm2", "padded")[i]
        print(name, mode, stage, request, response, request + response)
    if final != rows[-1]:
        raise ValueError("lease activity after the last park")


def check(work):
    print("build transport GET input-B response-B total-B (rented and returned)")
    for name in ARMS:
        for portable in (False, True):
            trial(work, name, portable)
    for control, expected in (("omit", "clear request omitted"), ("retain", "lease held at idle")):
        for portable in (False, True):
            try:
                trial(work, "small", portable, control)
            except ValueError as exc:
                if str(exc) != expected:
                    raise
            else:
                raise RuntimeError(f"{control} escaped")
        print("Caught on both transports:", expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--build", action="store_true", help="build disposable adapters before network isolation")
    args = parser.parse_args()
    if not __debug__:
        parser.error("reply checks require assertions")
    if args.build:
        for arm in ARMS:
            build(args.work.resolve(), arm)
    else:
        check(args.work.resolve())
