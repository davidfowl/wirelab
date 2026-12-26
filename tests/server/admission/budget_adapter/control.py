"""Challenge the shared .NET workload with one private counter per server."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.library.body_budget import ADAPTERS, check
from tests.server.admission.probe import ROOT, instrument


def run(work):
    shutil.copy(ROOT / "global.json", work)
    for directory in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / directory, work / directory, ignore=shutil.ignore_patterns("bin", "obj"))
    runtime, assembly, mode = ADAPTERS[".NET 11"]

    def exercise():
        subprocess.run([runtime, "build", "tests/library/csharp", "-c", "Release",
                        "--disable-build-servers", "-v:q"], cwd=work, check=True, timeout=180)
        check([runtime, str(work / assembly), mode], separate_stream=True)

    def reject(name, file, *changes):
        instrument(work / file, changes)
        try:
            exercise()
        except AssertionError as error:
            if str(error) != f"{name}, chunks need three: status 100, expected 503":
                raise
            print(f"Rejected private counters across {name}", flush=True)
        else:
            raise AssertionError(f"private counters across {name} passed the shared workload")
        finally:
            shutil.copyfile(ROOT / file, work / file)

    exercise()
    print("Shared counter passed all nine schedules", flush=True)
    # Keep the capacity unchanged but allocate a new counter per server.
    reject("listeners", "src/csharp/ServerApplication.cs",
           ("options.BodyBudget ?? new(options.MaxBufferedBodyBytes)",
            "new(options.BodyBudget?.Capacity ?? options.MaxBufferedBodyBytes)"))
    # Keep the library intact and omit the shared budget only in the hosts.
    # The listener pair must still pass before the driver detects this error.
    probe = "tests/library/csharp/BodyBudgetProbe.cs"
    serve = "client.GetStream(), shared, Buffered"
    reject("hosted connections", probe,
           (serve, "client.GetStream(), shared with { BodyBudget = null }, Buffered"))
    # Each group now shares internally. Each host reports the actual free
    # space in its own group. Only the mixed pair exposes the difference.
    reject("a listener and a hosted connection", probe,
           ("async Task Host(int port)", """var separate = new RequestBodyBudget(capacity);
        ValueTask<HttpResponse> ReportHost(HttpRequest request, CancellationToken token) =>
            request.Path == "/free" ? new(Number(separate.Available)) : Buffered(request, token);
        async Task Host(int port)"""),
           (serve, "client.GetStream(), shared with { BodyBudget = separate }, ReportHost"))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
