"""Try a positive receive once after a readiness report in a private export."""
from pathlib import Path
import sys

from ..session.edit import PIN


def replace(path, old, new):
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError("review pinned " + path.name)
    path.write_text(source.replace(old, new))


def edit(tree, fill=None):
    src = tree / "src/csharp"
    read = "        internal ValueTask<int> Read(Memory<byte> into, CancellationToken token)"
    replace(src / "SocketWatch.cs", read, """        // A readiness report can have outlived its bytes. Consume only
        // reports preceding this receive. A later report survives for
        // the next empty wait. Never park a positive window here.
        internal bool ReadReady(Memory<byte> into, CancellationToken token, out int count)
        {
            token.ThrowIfCancellationRequested();
            Consume();
            destination = into;
            try
            {
                if (!Try(out count, out var error)) return false;
                if (error != null) throw error;
                return true; // Includes EOF.
            }
            finally { destination = default; }
        }

""" + read)
    old = """            if (waiting is not null && transport is NetworkStream or WatchedStream)
            {
                var ready = transport.ReadAsync(Memory<byte>.Empty, readToken);
                if (!ready.IsCompleted) ReleaseBuffers();
                await ready;
            }
            end = await (late is not null && input.Length == 0
                ? late.ReadAsync(transport, readToken) : transport.ReadAsync(ReadWindow, readToken));"""
    replace(src / "Wire.cs", old, fill or """            if (waiting is not null && transport is WatchedStream watched)
            {
                // #296. A report is permission to try. On WouldBlock
                // keep the same idle slot, deadline and cancellation token.
                do
                {
                    var ready = watched.ReadAsync(Memory<byte>.Empty, readToken);
                    if (!ready.IsCompleted) ReleaseBuffers();
                    await ready;
                }
                while (!watched.Reader.ReadReady(ReadWindow, readToken, out end));
            }
            else
            {
                if (waiting is not null && transport is NetworkStream)
                {
                    var ready = transport.ReadAsync(Memory<byte>.Empty, readToken);
                    if (!ready.IsCompleted) ReleaseBuffers();
                    await ready;
                }
                end = await (late is not null && input.Length == 0
                    ? late.ReadAsync(transport, readToken) : transport.ReadAsync(ReadWindow, readToken));
            }""")


if __name__ == "__main__":
    edit(Path(sys.argv[1]))
