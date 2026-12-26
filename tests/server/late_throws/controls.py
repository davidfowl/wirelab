"""Run the ordinary throw and drain schedules against disposable .NET libraries."""
import csv
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = Path("bin/Release/net11.0")


def change(path, old, new):
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError(f"Expected one control site in {path.name}")
    path.write_text(source.replace(old, new))


def alter(lib, mode):
    metrics = lib / "ServerMetrics.cs"
    if mode == "token":
        change(metrics, " || deadline.Expired", "")
    elif mode == "strict":
        change(lib / "HttpResponseBody.cs", "bool Expired => clock.GetElapsedTime(start) >= limit;",
               "bool Expired => clock.GetElapsedTime(start) > limit;")
    elif mode == "restart":
        # Shift only the elapsed origin. The timer still fires as scheduled.
        change(lib / "ServerHandoff.cs", "        await transport.FlushAsync(token);",
               """        await transport.FlushAsync(token);
        deadline = new ResponseDeadline(token, clock.GetTimestamp(), options.HandoffTimeout, clock);""")
    elif mode == "late":
        # Keep the original token and abort samples. Move just the elapsed
        # check to the outer catch to isolate the effect of a slow cleanup.
        change(metrics, "    CancellationToken hostCancellation;",
               "    Http11.ResponseDeadline delayed;\n    CancellationToken hostCancellation;")
        change(metrics, "        callbackOutcome =", "        delayed = deadline;\n        callbackOutcome =")
        change(metrics, " || deadline.Expired", "")
        change(metrics, "if (callbackOutcome is { } cause) return cause;",
               """if (callbackOutcome is { } cause)
            return cause == Http11.ExchangeOutcome.ApplicationFailed && delayed.Expired ? phase : cause;""")
    else:
        raise ValueError(mode)


def execute(app, name):
    result = subprocess.run(["dotnet", name + ".dll"], cwd=app, text=True,
                            capture_output=True, timeout=90)
    rows = list(csv.reader(result.stdout.splitlines()))
    expected = 120 if name == "Probe" else 6
    if result.returncode not in (0, 1) or len(rows) != expected + 1:
        raise ValueError(result.stderr)
    values = {tuple(r[:-1]): r[-1] for r in rows[1:]}
    if len(values) != expected:
        raise ValueError("Duplicate schedules")
    return result.returncode, values


def check(mode, work):
    lib = work / "src/csharp"
    shutil.copy(ROOT / "global.json", work)
    shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    alter(lib, mode)
    project = lib / "Http11"
    subprocess.run(["dotnet", "build", "-c", "Release", "-v:q"], cwd=project, check=True, timeout=240)
    for name, path in (("Probe", HERE), ("Drain", HERE / "drain")):
        app = work / name
        shutil.copytree(path / OUT, app)
        code, base = execute(app, name)
        if code:
            raise ValueError("Unmodified driver failed")
        shutil.copy(project / OUT / "Http11.dll", app)
        code, observed = execute(app, name)
        if observed.keys() != base.keys():
            raise ValueError("Changed schedule")
        wrong = {k: v for k, v in observed.items() if v != base[k]}
        if mode == "restart":
            expected = {k: "ApplicationFailed" for k in base if name == "Probe" and
                        k[0] != "producer" and k[3] == "held" and k[4] != "-1" and k[5] == "0"}
        elif mode == "late":
            expected = {k: "ResponseTimeout" if k[0] == "producer" else "HandoffTimeout"
                        for k in base if name == "Drain" and k[1] == "-1"}
        else:
            offsets = {"0", "1"} if mode == "token" else {"0"}
            expected = {k: "ApplicationFailed" for k in base if
                        (k[3] == "held" and k[4] in offsets and k[5] == "0"
                         if name == "Probe" else k[1] in offsets)}
        if code != int(bool(expected)) or wrong != expected:
            raise ValueError(f"Unexpected disagreements in {mode} {name}: {wrong}")
        print(mode, name, len(wrong), "expected disagreements", flush=True)


if __name__ == "__main__":
    for variant in ("token", "strict", "late", "restart"):
        with tempfile.TemporaryDirectory() as tmp:
            check(variant, Path(tmp))
