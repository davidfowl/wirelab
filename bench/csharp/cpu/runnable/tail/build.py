"""Instrument disposable .NET and Go copies of the three-byte streaming workload."""
from pathlib import Path
import sys

from bench.csharp.idle_buffers.input.adaptive.latency.build import APP, HERE, STAMP, build_probe
from ..run import MEASURE, PEERS, WARM, WINDOWS
from . import client


def build(work):
    client.build(work)
    program = work / "Program.cs.in"
    source = (APP / program.name).read_text()
    for old, new in (
        ("listener.Start();", f"Stages.Prepare({WARM + WINDOWS * MEASURE + PEERS});\nlistener.Start();"),
        ("var response = new HttpResponse(200, bytes);",
         "var response = HttpResponse.Stream((body, _) => body.WriteAsync(bytes), bytes.Length);"),
    ):
        if source.count(old) != 1:
            raise ValueError("review probe application")
        source = source.replace(old, new)
    program.write_text(source + "\nStages.Save(args[1]);\n")

    anchor = "// One instance owns the unread bytes"
    session = "await connection.Session(lifetime, createApplication);"
    arrive = "if (phase == Http11.ExchangeOutcome.HeaderTimeout) active = true;"
    handler = "var operation = buffered.Handler(request!, token);"
    body = """                    await WriteSegmentAsync(destination, bytes, link);
                }
                buffer.Reset();"""
    produce = "await body.ProduceAsync(streaming, this, lifetime);"
    edits = [
        ("Wire.cs", anchor, (HERE / "Stages.cs.in").read_text() + "\n" + anchor),
        ("Application.cs", session, f"""connection.peerPort = ((System.Net.IPEndPoint)slot!.Peer!.RemoteEndPoint!).Port;
            {session}"""),
        ("ServerMetrics.cs", arrive, f"""if (!active && phase == Http11.ExchangeOutcome.HeaderTimeout)
            atRead = {STAMP};
        {arrive}"""),
        ("Application.cs", handler, f"atHandler = {STAMP};\n                {handler}"),
        ("HttpResponseBody.cs", "readonly Lock gate = new();",
         "internal long Submitted;\n    readonly Lock gate = new();"),
        ("HttpResponseBody.cs", body, f"""                    if (Submitted != 0 || bytes.Length != 3)
                        throw new InvalidOperationException("expected one three-byte body");
                    Submitted = {STAMP};
{body}"""),
        ("Application.cs", produce, f"""{produce}
            Stages.Add(peerPort, ++ordinal, atRead, atHandler, body.Submitted, {STAMP});
            atRead = atHandler = 0;"""),
    ]
    build_probe(work / "server", [program, APP / "Boundary.cs.in"], edits)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
