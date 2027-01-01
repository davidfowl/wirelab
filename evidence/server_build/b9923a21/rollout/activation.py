"""Exercise both archived C# libraries with one single-slot listener adapter on Linux."""
import argparse
import json
from pathlib import Path
import platform
import re
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory

from evidence.server_build import edge, reader, soak
from tests.library.activation.failover import pressure
from tests.library.activation.failover.pressure import require
from .run import RC9, RC10, targets

HOST = ("Activation.dll", "Activation.deps.json", "Activation.runtimeconfig.json")
PAIR = (RC9[:8], RC10[:8])


def build(root, library):
    """Compile only the test host. Both processes will use identical host bytes."""
    src = pressure.api.ROOT / pressure.api.PROBES / "csharp"
    for path in (*src.glob("*.cs"), pressure.api.ROOT / "Directory.Build.props", pressure.api.ROOT / "global.json"):
        shutil.copy(path, root)
    project = (src / "Activation.csproj").read_text()
    old = '<ProjectReference Include="../../../../src/csharp/Http11/Http11.csproj" />'
    require(project.count(old) == 1, "expected one project reference")
    shutil.copy(library, root)
    (root / "Activation.csproj").write_text(project.replace(old, '<Reference Include="Http11" HintPath="Http11.dll" />'))
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q", "-o", "out",
                    "-p:UseAppHost=false", f"-p:RestoreSources={root}", f"-p:PathMap={root}=/_/wirelab"],
                   cwd=root, check=True, timeout=180)


def prepare(root, archives):
    checks, probes = [], {}
    for name, archive, target in zip(PAIR, archives, targets(RC9), strict=True):
        stage = root / name
        _, check = edge.stage(stage, archive, target)
        checks.append(check)
        library = stage / soak.PROBE / "Http11.dll"
        if name == PAIR[0]:
            build(root, library)
        for file in HOST:
            shutil.copy(root / "out" / file, stage)
        shutil.copy(library, stage)
        probes[name] = pressure.api.Probe(["dotnet", stage / "Activation.dll"])

    def fingerprints():
        for check in checks:
            check()
        return {name: {file: edge.fingerprint(root / name / file) for file in (*HOST, "Http11.dll")}
                for name in PAIR}

    return probes, fingerprints


def schedule():
    for turn in (1, 2):
        for old, new in (PAIR, PAIR[::-1]):
            for retain in ((True, False) if turn == 1 else (False, True)):
                yield dict(round=turn, old=old, new=new, server="csharp", retain=retain)


def check_builds(files):
    require(set(files) == set(PAIR), "missing candidate")
    for name, target in zip(PAIR, targets(RC9), strict=True):
        require(set(files[name]) == {*HOST, "Http11.dll"}, "incomplete host")
        pressure.check_library({"csharp/Http11.dll": files[name]["Http11.dll"]},
                               target.record["files"][str(soak.PROBE / "Http11.dll")])
    for file in HOST:
        a, b = (files[name][file] for name in PAIR)
        require(a == b and re.fullmatch("[a-f0-9]{64}", a), "different activation hosts")


def validate(record):
    require("failure" not in record and re.fullmatch("[a-f0-9]{40}", record["observer"]), "incomplete run")
    require(record["runtime"] == "11.0.1" and record["archives"] == [t.digest for t in targets(RC9)],
            "different runtime or load archives")
    check_builds(record["before"])
    require(record["before"] == record["after"], "changed binaries")
    # failover.report.validate also requires three other adapters. Apply its
    # per-trial checks to just the C# observations from these two libraries.
    for key, row in zip(schedule(), record["trials"], strict=True):
        require("failure" not in row and all(row[k] == v for k, v in key.items()), "trial order")
        full = row["full"]
        require((full["depth"], full["limit"], full["state"]) == (pressure.QUEUED, pressure.BACKLOG, pressure.SYN_SENT)
                and full["wait_ns"] >= pressure.OBSERVE_MS * 1_000_000, "overflow observation")
        require(row["primary"] == pressure.EXIT and row["post"] == "Aabc", "upload after primary exit")
        keep = key["retain"]
        require(row["same"] is keep and row["pending"] == (pressure.QUEUED if keep else 0), "listener transfer")
        require(row["queued"] == ["B" if keep else "reset"] * pressure.QUEUED, "original clients")
        require(row["fresh"] == "B", "fresh client")
        require(all(row[k] > 0 for k in ("stop_to_exit_ns", "drain_ns", "replace_ns", "serve_ns")), "timing")


def capture(archives, record):
    require({name for _, name in socket.if_nameindex()} == {"lo"}, "use tools/netns.py")
    with TemporaryDirectory() as tmp:
        probes, fingerprints = prepare(Path(tmp), archives)
        record.update(kernel=platform.release(), arch=platform.machine(), runtime=reader._runtime(),
                      archives=[t.digest for t in targets(RC9)], before=fingerprints(), trials=[])
        check_builds(record["before"])
        for row in schedule():
            record["trials"].append(row)
            row.update(pressure.trial(probes[row["old"]], probes[row["new"]], row["retain"]))
        record["after"] = fingerprints()
        validate(record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="*", type=Path, help="RC9 load ZIP then RC10 writer ZIP")
    parser.add_argument("report", type=Path)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.replay:
        require(not args.archives, "replay takes only the report")
        validate(json.loads(args.report.read_text()))
    else:
        require(len(args.archives) == 2, "expected two load archives")
        with args.report.open("x") as out:
            result = dict(observer=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip())
            try:
                capture(args.archives, result)
            except BaseException as exc:
                result["failure"] = type(exc).__name__
                raise
            finally:
                print(json.dumps(result, indent=2), file=out)
    print("Eight C# handovers checked, eight queued GETs served and eight reset")
