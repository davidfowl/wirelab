"""Exercise public handoff APIs against the library and local direct servers."""
from pathlib import Path
import subprocess
import sys

from conformance import close_policy, echo_relay, tunnel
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
    # Name ".NET 11" and Blood to run without Rattle's native build.
    clients = {name: CLIENTS[name] for name in sys.argv[1:] or CLIENTS}
    if "Native Rattle" in clients and RATTLE.read_bytes() != RATTLE.with_suffix(".verdict").read_bytes():
        raise RuntimeError("Rattle handoff adapter differs from the verdict")
    for name, client in clients.items():
        print(name, tunnel.check(client), "CONNECT destination and close checks")
        print(name, close_policy.check([*client, "--handoff"]), "close policy schedules")
        echo_relay.check([*client, "--handoff"], counted=name != "Native Rattle")
        print(name, "passed delayed echo and three trace replays")
    public = [
        ([*CLIENTS[name], "--server-handoff", str(port)], port)
        for name, port in ((".NET 11", 18093), ("Native Rattle", 18096), ("Blood", 18097))
        if name in clients
    ]
    for command, port in [*DIRECT, *public]:
        with server(command, port):
            for name, client in clients.items():
                kinds = ["connect", "upgrade"]
                if (command, port) in public:
                    kinds.extend(["batch-connect", "batch-upgrade"])
                for kind in kinds:
                    count = [str(len(DATA))] if name != "Native Rattle" and kind == "batch-upgrade" else []
                    result = subprocess.run([*client, "--handoff", kind, str(port), *count],
                                            input=DATA, capture_output=True, timeout=12)
                    if result.returncode or result.stdout != DATA:
                        raise RuntimeError((name, command, kind, len(result.stdout), result.stderr[:400]))
                    print(name, kind, port, len(result.stdout), "bytes echoed")
