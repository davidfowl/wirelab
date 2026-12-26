"""Compare absolute-form target slicing in two private .NET 11 builds."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DRIVER = "Http11.Benchmarks.dll"


def change(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"expected exactly one {old!r}")
    return source.replace(old, new)


def candidate(source):
    # Leave the original target and the authority owned by the handler.
    source = change(source, "string? authority=null;", "string? authority=null;\n        int offset=0;")
    return change(source, """            raw=raw[end..];
        }
        if (!Component(raw,true)) throw new InvalidDataException();
        int query=raw.IndexOf('?');
        string path=query<0?raw:raw[..query];""", """            offset=end;
        }
        var suffix=raw.AsSpan(offset);
        if (!Component(suffix,true)) throw new InvalidDataException();
        int query=suffix.IndexOf('?');
        string path=raw.Substring(offset, query<0?suffix.Length:query);""")


def build(project):
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-p:AllowUnsafeBlocks=false", "-p:NuGetAudit=false", "-v:q"],
                   cwd=project, timeout=240, check=True)
    return project / "bin/Release/net11.0"


def prepare(work, *, checks=HERE / "Check.cs.in", check_type="TargetChecks",
            filename="Target.cs", transform=candidate):
    shutil.copy(ROOT / "global.json", work)
    lib = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    bench = work / "bench/dotnet"
    bench.mkdir(parents=True)
    shutil.copy(HERE.parent / "Http11.Benchmarks.csproj", bench)
    shared = work / "bench/csharp"
    shared.mkdir()
    shutil.copy(ROOT / "bench/csharp/Exchange.cs", shared)
    shutil.copy(checks, bench / "Check.cs")
    source = (HERE.parent / "Program.cs").read_text()
    sample = change((HERE / "Sample.cs.in").read_text(), "TargetChecks", check_type)
    (bench / "Program.cs").write_text(change(source, "var reports =", sample + "var reports ="))
    stock = build(bench)
    span = work / "candidate"
    shutil.copytree(stock, span)
    target = lib / filename
    target.write_text(transform(target.read_text()))
    changed = build(lib / "Http11")
    for ext in ("dll", "pdb"):
        shutil.copy(changed / f"Http11.{ext}", span)
    return {"stock": stock, "span": span}


def invoke(app, *args, **options):
    return subprocess.run(["dotnet", DRIVER, *args], cwd=app, check=True, timeout=360, **options)


def measure(apps, out, cases=("links", "absolute", "escaped", "long-target")):
    def sha(file):
        return hashlib.sha256(file.read_bytes()).hexdigest()

    hashes = {key: dict(driver=sha(path / DRIVER), library=sha(path / "Http11.dll"))
              for key, path in apps.items()}
    a, b = hashes.values()
    if a["driver"] != b["driver"] or a["library"] == b["library"]:
        raise ValueError("expected identical drivers and distinct libraries")
    for app in apps.values():
        invoke(app, "check")
    out.mkdir()
    (out / "builds.json").write_text(json.dumps(hashes, indent=2) + "\n")
    with (out / "CPU.jsonl").open("x") as log:
        for pair in range(1, 9):
            for key in (("stock", "span") if pair % 2 else ("span", "stock")):
                result = invoke(apps[key], "sample", *cases, text=True, stdout=subprocess.PIPE,
                                env=dict(os.environ, DOTNET_TieredCompilation="0"))
                samples = list(map(json.loads, result.stdout.splitlines()))
                print(json.dumps(dict(pair=pair, build=key, samples=samples)), file=log, flush=True)
            print("Finished pair", pair, flush=True)
    for index, key in enumerate(("stock", "span", "span", "stock"), 1):
        print("BenchmarkDotNet", index, key, flush=True)
        artifacts = apps[key].parent / f"results-{index}"
        result = invoke(apps[key], "--filter", *(f"*{name}*" for name in cases),
                        "--inProcess", "--warmupCount", "3", "--iterationCount", "5", "--iterationTime", "150",
                        "--exporters", "json", "--artifacts", str(artifacts), text=True, stdout=subprocess.PIPE)
        reports = list((artifacts / "results").glob("*-report-full-compressed.json"))
        if len(reports) != 1 or len(json.loads(reports[0].read_text())["Benchmarks"]) != len(cases):
            raise ValueError(result.stdout[-3000:])
        shutil.copy(reports[0], out / f"{index}-{key}.json")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        apps = prepare(Path(directory).resolve())
        if sys.argv[1:] == ["--check"]:
            for app in apps.values():
                invoke(app, "check")
        else:
            out = Path(sys.argv[1]).resolve()
            measure(apps, out)
            subprocess.run([sys.executable, HERE / "report.py", out], check=True)
