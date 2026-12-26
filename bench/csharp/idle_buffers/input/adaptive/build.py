"""Start listener-owned readers small, with at most one promotion per connection."""
from pathlib import Path
import sys

from ...build import build_probe
from ...capacity.build import HERE as APP, build_client

# Only the listener has a slot. Borrowed Streams and client connections
# keep the original receive window, even when backed by a NetworkStream.
ADAPTIVE = [
    ("Wire.cs", "Http11.ServerOptions settings, CancellationToken stopping) : IDisposable",
     """Http11.ServerOptions settings, CancellationToken stopping,
    int initialReadBytes = Http11.Limits.ReadBufferBytes) : IDisposable"""),
    ("Application.cs", "new Wire(stream, lifetime.Token, settings, draining)",
     """new Wire(stream, lifetime.Token, settings, draining,
            slot is null ? Http11.Limits.ReadBufferBytes : 512)"""),
    ("Wire.cs", "byte[] input = ArrayPool<byte>.Shared.Rent(Http11.Limits.ReadBufferBytes);",
     "byte[] input = ArrayPool<byte>.Shared.Rent(initialReadBytes);"),
    ("Wire.cs", "input.AsMemory(0, Http11.Limits.ReadBufferBytes);",
     "input.AsMemory(0, Math.Min(input.Length, Http11.Limits.ReadBufferBytes));"),
    ("Wire.cs", "        token.ThrowIfCancellationRequested();\n        pos = 0;",
     """        token.ThrowIfCancellationRequested();
        // #296. The unread guard has already returned for a pipelined
        // suffix. A full window suggests more work. Grow before the next
        // refill, when the old array holds no outstanding bytes.
        if (end == input.Length && end < Http11.Limits.ReadBufferBytes)
        {
            var previous = input;
            input = ArrayPool<byte>.Shared.Rent(Http11.Limits.ReadBufferBytes);
            ArrayPool<byte>.Shared.Return(previous, clearArray: true);
        }
        pos = 0;"""),
]


def build(work):
    build_client(work)
    # Keep echo validation out of the measured executables.
    echo = work / "Program.cs.in"
    source = (APP / echo.name).read_text()
    handle = "ValueTask.FromResult(response);"
    if source.count(handle) != 1:
        raise ValueError("review the probe handler")
    echo.write_text(source.replace(handle, """ValueTask.FromResult(request.Body.IsEmpty
        ? response : new HttpResponse(200, request.Body));"""))
    for kind, changes in (("stock", []), ("adaptive", ADAPTIVE)):
        for root, program in ((work / "echo", echo), (work, APP / echo.name)):
            build_probe(root / kind, [program, APP / "Boundary.cs.in"], changes)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
