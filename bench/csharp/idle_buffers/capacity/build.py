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


def build(work):
    work.mkdir(parents=True, exist_ok=True)
    # Keep the client alive long enough to sample memory with all peers open.
    go = (ROOT / "bench/scale/main.go").read_text()
    before, brace, after = go.rpartition("\n}")
    if not brace or after.strip() or 'dials.Load())' not in before.splitlines()[-1]:
        raise ValueError("review the scale client exit")
    source = work / "load.go"
    source.write_text(before + """
    _, err = bufio.NewReader(os.Stdin).ReadString('\\n')
    must(err)
}
""")
    subprocess.run(["go", "build", "-o", work / "load", source], check=True)
    for kind, changes in (("stock", []), ("grow", [SMALL, GROW]), ("compact", [SMALL])):
        build_probe(work / kind, [HERE / "Program.cs.in", HERE / "Boundary.cs.in"], changes)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
