"""Measure a zero-byte socket wait before renting the next full read window."""
from pathlib import Path
import sys
import subprocess
from tempfile import TemporaryDirectory

from ..build import ROOT, build_probe as compile_probe
from ..capacity.build import HERE as APP, build_client

READ = "        try { end = await transport.ReadAsync(ReadWindow, readToken); }"
WAIT = """        try
        {
            // #296. Fill has already returned for any unread suffix. Only a
            // listener-owned socket has an idle slot. Readiness consumes no
            // bytes and cannot stand in for a positive read or EOF.
            if (waiting is not null && transport is NetworkStream)
            {
                var ready = transport.ReadAsync(Memory<byte>.Empty, readToken);
                if (ready.IsCompleted)
                    await ready;
                else
                {
                    ArrayPool<byte>.Shared.Return(input, clearArray: true);
                    input = [];
                    try { await ready; }
                    finally
                    {
                        // The original retirement catch can still read queued
                        // bytes under the head deadline after cancellation.
                        input = ArrayPool<byte>.Shared.Rent(Http11.Limits.ReadBufferBytes);
                    }
                }
            }
            end = await transport.ReadAsync(ReadWindow, readToken);
        }"""
CHANGE = ("Wire.cs", READ, WAIT)

# #296. A failed replacement rent leaves input empty. The split line and
# response can still be leased from the preceding HTTP/1.1 exchange.
CLEANUP = ("Wire.cs", """        if (input.Length == 0) return;
        ArrayPool<byte>.Shared.Return(input, clearArray: true);
        input = [];
        if (splitLine != null) ArrayPool<byte>.Shared.Return(splitLine, clearArray: true);""",
           """        if (input.Length != 0)
        {
            ArrayPool<byte>.Shared.Return(input, clearArray: true);
            input = [];
        }
        if (splitLine != null)
        {
            ArrayPool<byte>.Shared.Return(splitLine, clearArray: true);
            splitLine = null;
        }""")


def build_probe(tree, templates, changes):
    # These historical controls edit the eager, NetworkStream-only reader.
    # Pin both arms to the last deployment study before SocketWatch (#296).
    with TemporaryDirectory() as temp:
        archive = subprocess.check_output(
            ["git", "archive", "83a89442", "src/csharp", "examples/csharp", "Directory.Build.props"],
            cwd=ROOT)
        subprocess.run(["tar", "-x", "-C", temp], input=archive, check=True)
        compile_probe(tree, templates, changes, root=Path(temp))


def build(work):
    build_client(work)
    for kind, edits in (("stock", []), ("wait", [CHANGE, CLEANUP])):
        build_probe(work / kind, [APP / "Program.cs.in", APP / "Boundary.cs.in"], edits)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
