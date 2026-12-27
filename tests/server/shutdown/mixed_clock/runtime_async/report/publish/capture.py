"""Bracket publication on the paired mixed-stop adapter, even during failure recovery."""
import argparse
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from time import monotonic_ns, sleep
from unittest.mock import patch

from .. import capture as pair
from ....decision.affinity.completion.runtime.stop.capture import STOP, HOST
from ....probe import instrument
from ....decision.capture import instrument_copy as writer_marks, observe as writer_observe


def instrument_copy(library, app):
    writer_marks(library, app)
    line = 'Console.WriteLine($"stopped {result} {Volatile.Read(ref successors)}");'
    instrument(app / "ShutdownProbe.cs", [
        ("var options = new ServerOptions", """using var file = System.IO.MemoryMappedFiles.MemoryMappedFile.CreateFromFile(
            Environment.GetEnvironmentVariable("STOP_PATH")!, FileMode.Open);
        using var marks = file.CreateViewAccessor();
        marks.Write(0, 0L);
        var delay = Environment.GetEnvironmentVariable("STOP_DELAY");
        var options = new ServerOptions"""),
        ("var result = await listener;", """var result = await listener;
        marks.Write(0, System.Diagnostics.Stopwatch.GetTimestamp());"""),
        ("Decision.Dump();", """marks.Write(8, System.Diagnostics.Stopwatch.GetTimestamp());
        Decision.Dump();"""),
        (line, """marks.Write(16, System.Diagnostics.Stopwatch.GetTimestamp());
        if (delay == "host") Thread.Sleep(1200);
        marks.Write(24, System.Diagnostics.Stopwatch.GetTimestamp());
        """ + line + """
        marks.Write(32, System.Diagnostics.Stopwatch.GetTimestamp());"""),
    ])


def observe(app, hold, delay):
    control = pair.shutdown.control_line
    stop = {}

    def receive(proc, expected, **kwargs):
        if expected not in (STOP, "remaining reports"):
            return control(proc, expected, **kwargs)
        point = pair.affinity.snapshot(proc.stdout)
        line = control(proc, expected, **kwargs)
        received = monotonic_ns()
        if line == STOP.encode("ascii"):
            if delay == "reader":
                sleep(1.2)
            stop.update(point, received=received, after=pair.affinity.sample(), returned=monotonic_ns())
        return line

    with TemporaryDirectory() as tmp:
        # Preallocate before launch. The driver can kill the host as soon as
        # the stop LF arrives. A missing final mark must remain visible.
        path = Path(tmp) / "stop"
        path.write_bytes(bytes(40))
        with (patch.dict(os.environ, STOP_PATH=str(path), STOP_DELAY=delay),
              patch.object(pair.shutdown, "control_line", receive)):
            row = writer_observe(app, hold)
        stop["host"] = dict(zip(HOST, struct.unpack("<5q", path.read_bytes()), strict=True))
        return dict(stop_delay=delay, stop_report=stop, **row)


def run(args):
    if args.prepare:
        with patch.object(pair, "instrument_copy", instrument_copy):
            print(pair.prepare(args.traced))
        return True
    plain, traced = args.plain.resolve(), args.traced.resolve()
    original = os.sched_getaffinity(0)
    cpus = sorted(original)[:2]
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "2" or len(cpus) != 2:
        raise ValueError("need two CPUs and DOTNET_PROCESSOR_COUNT=2")
    try:
        if args.controls:
            pins = pair.identity(traced)
            controls = [("none", d) for d in ("none", "host", "reader")] + [(h, "none") for h in pair.MODES]
            for hold, delay in (reversed(controls) if args.reverse else controls):
                with patch.object(pair, "observe", lambda app, mode: observe(app, mode, delay)):
                    row = pair.stop(traced, *cpus, {}, True, hold)
                pair.affinity.emit(dict(cpus=cpus, binaries=pins, **row))
            return pair.identity(traced) == pins
        with patch.object(pair, "observe", lambda app, mode: observe(app, mode, "none")):
            return pair.capture(plain, traced, args.tree, json.loads(args.graph.read_text())
                                if args.graph else None, (), args.isolated)
    finally:
        os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plain", type=Path)
    parser.add_argument("traced", type=Path)
    parser.add_argument("tree", type=Path, nargs="?")
    parser.add_argument("graph", type=Path, nargs="?")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--prepare", action="store_true")
    group.add_argument("--controls", action="store_true")
    group.add_argument("--isolated", type=int, nargs="+", choices=range(1, len(pair.PLAN)+1))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.reverse and not args.controls:
        parser.error("use --reverse only with --controls")
    if args.prepare or args.controls or args.isolated:
        if args.tree or args.graph:
            parser.error("omit build inputs")
    elif not (args.tree and args.graph):
        parser.error("supply fresh compiler tree and graph")
    raise SystemExit(int(not run(args)))
