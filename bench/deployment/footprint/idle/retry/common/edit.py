"""Try the same empty read for both transports in a private export."""
from pathlib import Path
import sys

from ..edit import PIN, edit as retry


def edit(tree):
    retry(tree, """            while (true)
            {
                if (waiting is not null && transport is NetworkStream or WatchedStream)
                {
                    var ready = transport.ReadAsync(Memory<byte>.Empty, readToken);
                    if (!ready.IsCompleted) ReleaseBuffers();
                    await ready;

                    // #296. A stale report goes back to the same empty wait
                    // with the original slot, deadline and cancellation token.
                    if (transport is WatchedStream watched)
                    {
                        if (!watched.Reader.ReadReady(ReadWindow, readToken, out end)) continue;
                        break;
                    }
                }
                end = await (late is not null && input.Length == 0
                    ? late.ReadAsync(transport, readToken) : transport.ReadAsync(ReadWindow, readToken));
                break;
            }""")


if __name__ == "__main__":
    edit(Path(sys.argv[1]))
