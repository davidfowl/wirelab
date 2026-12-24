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
    public_port = 18093
    public = [*CLIENTS[".NET 11"], "--server-handoff", str(public_port)]
    for command, port in [*DIRECT, (public, public_port)]:
        with server(command, port):
            for name, client in CLIENTS.items():
                for kind in ("connect", "upgrade"):
                    result = subprocess.run([*client, "--handoff", kind, str(port)],
                                            input=DATA, capture_output=True, timeout=12)
                    if result.returncode or result.stdout != DATA:
                        raise RuntimeError((name, command, kind, len(result.stdout), result.stderr[:400]))
                    print(name, kind, port, len(result.stdout), "bytes echoed")
