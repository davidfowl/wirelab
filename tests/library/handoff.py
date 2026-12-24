"""Exercise public handoff APIs against the library and local direct servers."""
from pathlib import Path
import subprocess

from tests.direct_checks import DIRECT
from tests.interop import server
from tests.streaming.handoff_checks import DATA

RATTLE = Path("src/rattle/bazel-bin/handler_checks")
CLIENTS = {
    ".NET 11": ["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll"],
    "Blood": ["tests/library/blood/checks"],
    "Native Rattle": [str(RATTLE)],
}


if __name__ == "__main__":
    if RATTLE.read_bytes() != RATTLE.with_suffix(".verdict").read_bytes():
        raise RuntimeError("Rattle handoff adapter differs from the verdict")
    public = [
        ([*CLIENTS[name], "--server-handoff", str(port)], port)
        for name, port in ((".NET 11", 18093), ("Native Rattle", 18096), ("Blood", 18097))
    ]
    for command, port in [*DIRECT, *public]:
        with server(command, port):
            for name, client in CLIENTS.items():
                kinds = ["connect", "upgrade"]
                if (command, port) in public:
                    kinds.extend(["batch-connect", "batch-upgrade"])
                for kind in kinds:
                    result = subprocess.run([*client, "--handoff", kind, str(port)],
                                            input=DATA, capture_output=True, timeout=12)
                    if result.returncode or result.stdout != DATA:
                        raise RuntimeError((name, command, kind, len(result.stdout), result.stderr[:400]))
                    print(name, kind, port, len(result.stdout), "bytes echoed")
