"""Compare a two-byte hint and normal growth, using the same libraries on both transports."""
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from bench.dotnet.absolute import report, run
from bench.dotnet.header_capacity.run import CASES

HERE = Path(__file__).resolve().parent
STOCK = "                    if (headers != null) headers.Add(new(name, value));"
HINT = r'''                    if (headers != null)
                    {
                        // A buffered blank line means one field. Reserve just its slot.
                        // RequestLine still consumes the delimiter, including on split reads.
                        if (count == 0 && input.AsSpan(pos, end - pos).StartsWith("\r\n"u8))
                            headers.Capacity = 1;
                        headers.Add(new(name, value));
                    }'''


def prepare(work):
    # Keep the #196 ownership checks. Inspect capacity only in this private experiment.
    checks = (HERE.parent / "Check.cs.in").read_text()
    checks = run.change(checks, "        int[] counts", '''        if (Environment.GetEnvironmentVariable("HTTP11_ARM") is string arm)
            await Boundaries.CheckAsync(arm == "span");
        int[] counts''')
    boundary = (HERE / "Boundaries.cs.in").read_text()
    combined = work / "Combined.cs"
    combined.write_text(checks + "\n" + boundary[boundary.index("internal static class Boundaries"):])
    apps = run.prepare(work, checks=combined, check_type="HeaderChecks", filename="Server.cs",
                       transform=lambda s: run.change(s, STOCK, HINT))
    for arm, app in apps.items():
        run.invoke(app, "check", env=dict(os.environ, HTTP11_ARM=arm))
    return apps


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


ARTIFACTS = {"Paired.dll", "Paired.deps.json", "Paired.runtimeconfig.json", "Http11.dll"}


def verify_builds(inline, builds):
    report.validate_builds(inline)
    if set(builds) != {"before", "control", "after"} or set(builds["before"]) != ARTIFACTS:
        raise ValueError("missing or extra probe artifacts")
    if not all(re.fullmatch("[a-f0-9]{64}", h) for h in builds["before"].values()):
        raise ValueError("invalid probe hash")
    for name, arm in (("before", "stock"), ("control", "stock"), ("after", "span")):
        if builds[name] != {**builds["before"], "Http11.dll": inline[arm]["library"]}:
            raise ValueError(f"unexpected probe or library for {name}")


def build_probes(work, apps, out):
    probe = work / "bench/paired"
    probe.mkdir()
    for file in ("Paired.csproj", "Program.cs"):
        shutil.copy(run.ROOT / "bench/paired" / file, probe)
    host = run.build(probe)
    builds = {}
    for label, arm in (("before", "stock"), ("control", "stock"), ("after", "span")):
        folder = work / label
        shutil.copytree(host, folder)
        shutil.copy(apps[arm] / "Http11.dll", folder)
        builds[label] = {name: digest(folder / name) for name in sorted(ARTIFACTS)}
    verify_builds(json.loads((out / "builds.json").read_text()), builds)
    (out / "sockets.json").write_text(json.dumps(builds, indent=2) + "\n")


def sockets(work, apps, out):
    build_probes(work, apps, out)
    for name, label in (("aa", "control"), ("ab", "after")):
        print("loopback", name, flush=True)
        with (out / f"{name}.csv").open("x") as csv:
            subprocess.run([sys.executable, "-m", "bench.paired.run", "--trials", "8", "--warmup", "32",
                            "--rounds", "64", "--before", work / "before/Paired.dll",
                            "--after", work / label / "Paired.dll"], stdout=csv, check=True, cwd=run.ROOT)


def replay(out):
    from . import sockets as analysis
    inline = json.loads((out / "builds.json").read_text())
    builds = json.loads((out / "sockets.json").read_text())
    verify_builds(inline, builds)
    report.report(out, CASES)
    analysis.report(out)


def main(args):
    if not __debug__:
        raise RuntimeError("enable Python assertions for wire checks")
    if len(args) != 1:
        raise SystemExit("expected --check, --report or a new output directory")
    if args[0] == "--report":
        return replay(HERE / "results")
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory).resolve()
        apps = prepare(work)
        if args[0] == "--check":
            return
        out = Path(args[0]).resolve()
        run.measure(apps, out, CASES)
        sockets(work, apps, out)
        replay(out)


if __name__ == "__main__":
    main(sys.argv[1:])
