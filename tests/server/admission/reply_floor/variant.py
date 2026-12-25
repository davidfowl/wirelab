"""Change a disposable .NET server copy only. Compare against untouched sources."""
from pathlib import Path
import shutil
import subprocess

from tests.server.admission.probe import ROOT, instrument


def apply(lib):
    if lib.resolve() == (ROOT / "src/csharp").resolve():
        raise ValueError("expected a private copy")
    # The worker writes this flag before publishing the next idle stamp.
    # Activation and reuse keep the original nonnegative stamp as the CAS key.
    instrument(lib / "ServerMetrics.cs", [
        ("if (outcome == Http11.ExchangeOutcome.Completed) phase = Http11.ExchangeOutcome.HeaderTimeout;",
         """if (outcome == Http11.ExchangeOutcome.Completed)
        {
            if (idleSlot is { } slot) slot.Replied = true;
            phase = Http11.ExchangeOutcome.HeaderTimeout;
        }"""),
    ])
    instrument(lib / "IdleSlots.cs", [
        ("internal Socket? Peer;", "internal Socket? Peer;\n        internal bool Replied;"),
        ("Peer = null;", "Peer = null;\n            Replied = false;"),
        ("if (since < 0 || since > cutoff) continue;",
         "if (since < 0 || since > cutoff - (slots[i].Replied ? 200 : 0)) continue;"),
    ])


def build(root: Path, candidate: bool):
    root.mkdir()
    shutil.copy(ROOT / "global.json", root)
    for folder in ("examples/csharp", "src/csharp"):
        shutil.copytree(ROOT / folder, root / folder, ignore=shutil.ignore_patterns("bin", "obj"))
    if candidate:
        apply(root / "src/csharp")
    app = root / "examples/csharp"
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-v:q", f"-p:PathMap={root}=/src"], cwd=app, check=True, timeout=240)
    return app / "bin/Release/net11.0/Example.dll"
