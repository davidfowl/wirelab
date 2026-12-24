"""The public .NET client takes over a real socket from each local direct peer."""
import subprocess

from tests.direct_checks import DIRECT
from tests.interop import server
from tests.streaming.handoff_checks import DATA

if __name__ == "__main__":
    for command, port in DIRECT:
        with server(command, port):
            for kind in ("connect", "upgrade"):
                result = subprocess.run(["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll",
                                         "--handoff", kind, str(port)], input=DATA, capture_output=True, timeout=12)
                if result.returncode or result.stdout != DATA:
                    raise RuntimeError((command, kind, len(result.stdout), result.stderr[:400]))
                print(kind, port, len(result.stdout), "bytes echoed")
