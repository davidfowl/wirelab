"""Measure a zero-byte socket wait before renting the next full read window."""
from pathlib import Path
import sys

from ..build import build_probe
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


def build(work):
    build_client(work)
    for kind, edits in (("stock", []), ("wait", [CHANGE])):
        build_probe(work / kind, [APP / "Program.cs.in", APP / "Boundary.cs.in"], edits)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
