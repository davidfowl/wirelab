"""Instrument only the combined, buffered GET path in two disposable copies."""
from pathlib import Path
import sys

from ..build import ADAPTIVE, APP, build_probe
from ....capacity.run import MEASURE, PEERS, WARM

HERE = Path(__file__).parent
STAMP = "System.Diagnostics.Stopwatch.GetTimestamp()"


def build(work):
    work.mkdir(parents=True, exist_ok=True)
    program = work / "Program.cs.in"
    source = (APP / program.name).read_text()
    if source.count("listener.Start();") != 1:
        raise ValueError("check server start")
    program.write_text(source.replace("listener.Start();",
                                     f"Stages.Prepare({WARM + MEASURE + PEERS});\nlistener.Start();")
                       + "\nStages.Save(args[1]);\n")
    anchor = "// One instance owns the unread bytes"
    session = "await connection.Session(lifetime, createApplication);"
    arrive = "if (phase == Http11.ExchangeOutcome.HeaderTimeout) active = true;"
    handler = "var operation = buffered.Handler(request!, token);"
    submit = "await deadline.WriteAsync(transport, output.Written[headStart..], only);"
    edits = [
        ("Wire.cs", anchor, (HERE / "Stages.cs.in").read_text() + "\n" + anchor),
        ("Application.cs", session, f"""connection.peerPort = ((System.Net.IPEndPoint)slot!.Peer!.RemoteEndPoint!).Port;
            {session}"""),
        ("ServerMetrics.cs", arrive, f"""if (!active && phase == Http11.ExchangeOutcome.HeaderTimeout)
            atRead = {STAMP};
        {arrive}"""),
        ("Application.cs", handler, f"atHandler = {STAMP};\n                {handler}"),
        ("Application.cs", submit + "\n        if (streaming != null)", f"""if (placement != BodyWrite.Combined || headStart != 0 || streaming != null)
            throw new InvalidOperationException("expected one combined write");
        long atSubmit = {STAMP};
        {submit}
        Stages.Add(peerPort, ++ordinal, atRead, atHandler, atSubmit, {STAMP});
        atRead = atHandler = 0;
        if (streaming != null)"""),
    ]
    for name, policy in (("stock", []), ("adaptive", ADAPTIVE)):
        build_probe(work / name, [program, APP / "Boundary.cs.in"], policy + edits)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
