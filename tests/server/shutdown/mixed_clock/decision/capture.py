"""Observe the final .NET deadline check, public task and first report separately."""
import argparse
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from time import monotonic_ns
from unittest.mock import patch

from ..capture import trial, record, shutdown
from ..probe import build, instrument

HERE = Path(__file__).parent
HOLDS = ("none", "check", "commit", "report", "lease")
THIRD = ("none", "third-before", "third-after", "last", "check")
FIELDS = ("checking", "checked", "passed", "start", "end", "status", "final",
          "released", "acknowledged", "receipt")


def instrument_copy(library, app):
    shutil.copy(HERE / "Decision.cs", library / "Http11")
    instrument(library / "Server.cs", [
        ("deadline.Token.Register(() =>\n                Volatile.Write(ref MixedClock.CancelCallback, Stopwatch.GetTimestamp()));",
         """deadline.Token.Register(() => {
                Volatile.Write(ref MixedClock.CancelCallback, Stopwatch.GetTimestamp());
                Decision.Sample();
            });"""),
    ])
    instrument(app / "ShutdownProbe.cs", [
        ("var report = ReportAsync(pending, id);", """if (id == '2') Decision.Second.Track(pending);
                        if (id == '3') Decision.Third.Track(pending);
                        var report = ReportAsync(pending, id);"""),
        ("MixedClock.Dump();", "Decision.Dump();\n        MixedClock.Dump();"),
    ])
    instrument(library / "Http11/Clock.cs", [
        ("await cancelled.Task;\n        }", "await cancelled.Task;\n            await Decision.Sampled;\n        }"),
    ])
    # Match the sampled single-buffer send. The class also has a two-buffer
    # overload with its own final Check. A failing transport skips this site.
    sample = """                await MixedClock.Transport(bytes.Span[0] - '0', sent, Token);
        }
"""
    instrument(library / "HttpResponseBody.cs", [
        (sample + "        last?.HandedOver();\n        Check();", sample + """        last?.HandedOver();
        if (bytes.Length == 16 * 1024 * 1024 && bytes.Span[0] is (byte)'2' or (byte)'3')
        {
            bool third = bytes.Span[0] == (byte)'3';
            var decision = third ? Decision.Third : Decision.Second;
            if (third && MixedClock.Hold == "third-before")
            {
                await Decision.Sampled;
                await MixedClock.WaitForFirst(Token);
            }
            decision.Enter(Token);
            bool passed = false;
            try
            {
                Check();
                passed = true;
            }
            finally { decision.Leave(passed); }
            if (!third && MixedClock.Hold == "commit") await Decision.Sampled;
            if (third && MixedClock.Hold == "third-after")
            {
                await Decision.Sampled;
                await MixedClock.WaitForFirst(Token);
            }
        }
        else Check();"""),
        ("bool success = false, sending = false;", """bool success = false, sending = false;
        bool delayTask = false;"""),
        ("buffer.Fill(length, writer, chunked);", """buffer.Fill(length, writer, chunked);
                    delayTask = MixedClock.Hold == "lease" && length == 16 * 1024 * 1024 &&
                        buffer.Written.Span[0] == (byte)'2';"""),
        ("""        }
    }

    internal async ValueTask ProduceAsync""", """        }
        if (delayTask) await Decision.Second.AfterRelease();
    }

    internal async ValueTask ProduceAsync"""),
    ])


def observe(app, mode):
    with TemporaryDirectory() as root:
        path = Path(root) / "decision"
        control = shutdown.control_line
        received = None

        def acknowledge(proc, expected, **kwargs):
            nonlocal received
            line = control(proc, expected, **kwargs)
            if mode == "lease" and expected == "written 2":
                received = monotonic_ns()
                path.with_suffix(".ack").touch(exist_ok=False)
            return line

        with (patch.dict(os.environ, DECISION_TRACE=str(path)),
              patch.object(shutdown, "control_line", acknowledge)):
            row = trial(app, mode)
        if received is not None:
            row["received"] = received
        if path.exists():
            second, third = path.read_text().splitlines()
            row["decision"] = record(second, "writer2", FIELDS + ("cancelledAtCheck",))
            row["third"] = record(third, "writer3", FIELDS + ("cancelledAtCheck",))
        return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("--blocks", type=int, default=1)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--third", action="store_true", help="hold writer 3 around the final check")
    group.add_argument("--ordinary", action="store_true", help="no induced holds")
    args = parser.parse_args()
    if args.blocks < 1 or os.getenv("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("use positive blocks and DOTNET_PROCESSOR_COUNT=2")
    modes = ("none",) if args.ordinary else (THIRD if args.third else HOLDS)
    rows = []
    for block in range(args.blocks):
        for mode in modes if block % 2 == 0 else reversed(modes):
            row = observe(args.app, mode)
            print(json.dumps(row, separators=(",", ":")), flush=True)
            rows.append(row)
    if args.ordinary:
        raise SystemExit(int(any("error" in row["verdict"] for row in rows)))
    from .replay import controls
    controls(rows, third=args.third)
