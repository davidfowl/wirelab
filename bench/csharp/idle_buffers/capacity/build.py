"""Build three disposable .NET probes and a checked scale client with an exit barrier."""
from pathlib import Path
import subprocess
import sys

from ..build import build_probe, CHANGES, ROOT

HERE = Path(__file__).resolve().parent
SMALL = ("ResponseBuffer.cs", *CHANGES["compact"])
# Preserve the old opportunity to combine a non-chunked body with the head.
# Append calls Reserve to grow the actual storage only after selecting Combined.
GROW = ("Application.cs", "data.Length, output.Free);",
        "data.Length, Math.Max(output.Free, Limits.LineBytes - output.Count));")


def build_client(work):
    work.mkdir(parents=True, exist_ok=True)
    # Check the lifetime of the original sockets on both sides of the CPU interval.
    go = (ROOT / "bench/scale/main.go").read_text()
    before, brace, after = go.rpartition("\n}")
    if not brace or after.strip() or 'dials.Load())' not in before.splitlines()[-1]:
        raise ValueError("review the scale client exit")
    ready = 'fmt.Println("ready")'
    if before.count(ready) != 1:
        raise ValueError("review the scale client warmup")
    before = before.replace(ready, """
    if dials.Load() != int64(connections) {
        panic("reconnect during warmup")
    }
    fmt.Println("ready")""")
    source = work / "load.go"
    source.write_text(before + """
    _, err = bufio.NewReader(os.Stdin).ReadString('\\n')
    must(err)
    // Each peer appears once. Never dial or put it back during the audit.
    if len(idle) != connections {
        panic("missing peer")
    }
    buffer := make([]byte, 64<<10)
    for range connections {
        c := <-idle
        if !exchange(c, request, want, buffer) {
            panic("unexpected close on final sweep")
        }
        must(c.peer.Close())
    }
}
""")
    subprocess.run(["go", "build", "-o", work / "load", source], check=True)


def build(work):
    build_client(work)
    for kind, changes in (("stock", []), ("grow", [SMALL, GROW]), ("compact", [SMALL])):
        build_probe(work / kind, [HERE / "Program.cs.in", HERE / "Boundary.cs.in"], changes)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
