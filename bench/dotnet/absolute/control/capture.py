"""Run two adjacent comparisons in each block, counterbalancing both orders."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run as prior


def candidate(source):
    # Keep the original origin-form path, including the queryless case.
    return prior.change(source, "            raw=raw[end..];", """            var suffix=raw.AsSpan(end);
            if (!Component(suffix,true)) throw new InvalidDataException();
            int length=suffix.IndexOf('?');
            if (length<0) length=suffix.Length;
            return (length==0?"/":raw.Substring(end,length),authority);""")


def prepare(work):
    root = prior.ROOT
    shutil.copy(root / "global.json", work)
    lib = work / "src/csharp"
    shutil.copytree(root / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    bench = work / "bench/dotnet"
    bench.mkdir(parents=True)
    shutil.copy(prior.HERE.parent / "Http11.Benchmarks.csproj", bench)
    (work / "bench/csharp").mkdir()
    shutil.copy(root / "bench/csharp/Exchange.cs", work / "bench/csharp")
    checks = (prior.HERE / "Check.cs.in").read_text()
    anchor = '            new("http://a.test",'
    (bench / "Check.cs").write_text(prior.change(checks, anchor, (HERE / "More.cs.in").read_text() + anchor))
    source = (prior.HERE.parent / "Program.cs").read_text()
    (bench / "Program.cs").write_text(prior.change(
        source, "var reports =", (prior.HERE / "Sample.cs.in").read_text() + "var reports ="))
    stock = prior.build(bench)
    variant = work / "variant"
    shutil.copytree(stock, variant)
    target = lib / "Target.cs"
    target.write_text(candidate(target.read_text()))
    built = prior.build(lib / "Http11")
    for ext in ("dll", "pdb"):
        shutil.copy(built / f"Http11.{ext}", variant)
    return stock, variant


def schedule():
    for block in range(8):
        control = ["same1", "same2"]
        trial = ["stock", "slice"]
        if block & 1:
            trial.reverse()
        if block & 2:
            control.reverse()
        for arm in (control + trial if block < 4 else trial + control):
            yield block + 1, arm


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(work, out):
    stock, variant = prepare(work)
    for app in (stock, variant):
        prior.invoke(app, "check")
    if out is not None:
        measure(stock, variant, out)


def measure(stock, variant, out):
    affinity = sorted(os.sched_getaffinity(0))
    if len(affinity) != 1:
        raise ValueError("select one available CPU with taskset")
    out.mkdir()
    meta = dict(cpu=affinity[0], sdk=subprocess.check_output(["dotnet", "--version"], text=True).strip(),
                runtime=subprocess.check_output(["dotnet", "--list-runtimes"], text=True).splitlines(),
                tiering=0, processors=2)
    (out / "host.json").write_text(json.dumps(meta, indent=2) + "\n")
    with (out / "runs.jsonl").open("x") as log:
        for block, arm in schedule():
            app = variant if arm == "slice" else stock
            driver, library = digest(app / prior.DRIVER), digest(app / "Http11.dll")
            result = prior.invoke(app, "sample", text=True, stdout=subprocess.PIPE,
                                  env=dict(os.environ, DOTNET_TieredCompilation="0", DOTNET_PROCESSOR_COUNT="2"))
            samples = list(map(json.loads, result.stdout.splitlines()))
            print(json.dumps(dict(block=block, arm=arm, driver=driver, library=library, samples=samples)),
                  file=log, flush=True)
            print(block, arm, flush=True)


if __name__ == "__main__":
    arg, = sys.argv[1:]
    with tempfile.TemporaryDirectory() as temp:
        run(Path(temp), None if arg == "--check" else Path(arg))
