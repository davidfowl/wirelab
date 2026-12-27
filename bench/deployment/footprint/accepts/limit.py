"""Change a disposable listener, including the copy with #233 startup hooks."""
from pathlib import Path
import sys

from tests.server.admission.probe import ROOT, instrument


def limit(path, late=False):
    if path.resolve() == (ROOT / "src/csharp/Server.cs").resolve():
        raise ValueError("use a disposable copy")
    prefix = "var idle = new IdleSlots("
    attempt = "accepted = await listener.AcceptAsync(accepting);"
    if "Interlocked.Increment(ref Hooks.Attempts);" in path.read_text():
        attempt = "Interlocked.Increment(ref Hooks.Attempts); " + attempt
    # The stop token can be cancelled while a slot waits behind the four
    # accepts. Do not arm another read of the backlog after seeing stop.
    replacement = """try
                {
                    await permits.WaitAsync(accepting);
                    try
                    {
                        if (draining.IsCancellationRequested || accepting.IsCancellationRequested) return;
                        ATTEMPT
                    }
                    finally { permits.Release(); }
                }"""
    changes = [(prefix, "using var permits = new SemaphoreSlim(4, 4);\n        " + prefix)]
    if late:
        # Counterexample. Keep a permit through the handler on success.
        replacement = (replacement
                       .replace("await permits.", "bool handedOff = false;\n                    await permits.")
                       .replace("ATTEMPT", "ATTEMPT\n                        handedOff = true;")
                       .replace("finally { permits", "finally { if (!handedOff) permits"))
        marker = "// Only admitted peers installed a slot."
        changes.append((marker, "permits.Release();\n                    " + marker))
    changes.append(("try { " + attempt + " }", replacement.replace("ATTEMPT", attempt)))
    instrument(path, changes)


if __name__ == "__main__":
    limit(Path(sys.argv[1]), late="--late" in sys.argv[2:])
