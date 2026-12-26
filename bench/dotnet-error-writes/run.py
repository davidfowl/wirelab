"""Build one driver, then run both .NET libraries from private copies."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys

from variant import HERE, prepare, replace

OUTPUT = Path("bin/Release/net11.0")


def build(project):
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-p:AllowUnsafeBlocks=false", "-v:q"], cwd=project, check=True, timeout=240)
    return project / OUTPUT


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def setup(work):
    prepare(work / "stock", False)
    bench = work / "stock/bench" / HERE.name
    bench.mkdir(parents=True)
    for name in ("ErrorWrites.csproj", "Exchange.cs", "Program.cs"):
        shutil.copy(HERE / name, bench)
    original = build(bench)
    lib = prepare(work / "utf8", True)
    shipped = build(lib)
    apps = {}
    for key, path in (("stock", original), ("utf8", shipped)):
        app = work / ("run-" + key)
        shutil.copytree(original, app)
        if key == "utf8":
            for ext in ("dll", "pdb"):
                shutil.copy(path / ("Http11." + ext), app)
        apps[key] = app / "ErrorWrites.dll"
    return apps


def invoke(app, *args, **kwargs):
    return subprocess.run(["dotnet", str(app), *args], cwd=app.parent, timeout=360, **kwargs)


def controls(work, app):
    lib = work / "utf8/src/csharp/Http11"
    writer = lib.parent / "ResponseBuffer.cs"
    original = writer.read_text()
    for old, new, message in (
        ("Reset();", "", "Incorrect status or Date for staged"),
        ("if (!head) output.Append", "output.Append", "Incorrect fields or content for head505"),
        # The old socket-free sweep let this exact length change through.
        ("Content-Length: 18", "Content-Length: 19", "Incorrect fields or content for get505"),
        ("return WriteBytes(output.Written);\n    }\n\n    ValueTask WriteVersionError",
         "var pending = WriteBytes(output.Written); output.Dispose(); return pending;\n    }\n\n    ValueTask WriteVersionError",
         "Response changed during suspended write for handler"),
    ):
        writer.write_text(original)
        replace(writer, old, new)
        changed = build(lib)
        shutil.copy(changed / "Http11.dll", app.parent)
        result = invoke(app, "check", capture_output=True, text=True)
        if not result.returncode or message not in result.stderr:
            raise ValueError(f"control expected {message}: {result.stdout} {result.stderr}")
        print("Caught", message, flush=True)


def measure(apps, out):
    for index, key in enumerate(("stock", "utf8", "utf8", "stock"), 1):
        name = f"{index}-{key}"
        print("Measuring", name, flush=True)
        app = apps[key]
        with (out / f"{name}.jsonl").open("x") as file:
            invoke(app, "sample", stdout=file, check=True)
        artifacts = app.parent / f"results-{index}"
        with (artifacts.parent / "bdn.log").open("w") as file:
            result = invoke(app, "--filter", "*", "--inProcess", "--warmupCount", "3",
                            "--iterationCount", "5", "--iterationTime", "150", "--exporters", "json",
                            "--artifacts", str(artifacts), stdout=file, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError((app.parent / "bdn.log").read_text()[-3000:])
        report, = (artifacts / "results").glob("*-report-full-compressed.json")
        shutil.copy(report, out / f"{name}.json")


def repeat(apps, out):
    # One fresh process per arm. Reverse both orderings independently.
    with (out / "repeat.jsonl").open("x") as file:
        for pair in range(1, 9):
            for tiered in ((1, 0) if pair % 2 else (0, 1)):
                for key in (("stock", "utf8") if pair % 4 in (1, 0) else ("utf8", "stock")):
                    result = invoke(apps[key], "sample", text=True, stdout=subprocess.PIPE, check=True,
                                    env=dict(os.environ, DOTNET_TieredCompilation=str(tiered)))
                    print(json.dumps(dict(pair=pair, tiered=tiered, build=key,
                                          samples=list(map(json.loads, result.stdout.splitlines())))),
                          file=file, flush=True)
            print("Finished pair", pair, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="new output directory for two paired measurements")
    parser.add_argument("--repeat", type=Path, help="new directory for eight CPU pairs per tiering mode")
    parser.add_argument("--controls", action="store_true")
    parser.add_argument("--proof", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder).resolve()
        apps = setup(work)
        hashes = {key: {p.name: sha(p) for p in (app, app.with_name("Http11.dll"))}
                  for key, app in apps.items()}
        if (hashes["stock"]["ErrorWrites.dll"] != hashes["utf8"]["ErrorWrites.dll"]
                or hashes["stock"]["Http11.dll"] == hashes["utf8"]["Http11.dll"]):
            raise RuntimeError("expected one driver and two libraries")
        for app in apps.values():
            invoke(app, "check", check=True)
        if args.out:
            args.out.mkdir()
            (args.out / "builds.json").write_text(json.dumps(hashes, indent=2) + "\n")
            measure(apps, args.out)
        if args.repeat:
            args.repeat.mkdir()
            (args.repeat / "builds.json").write_text(json.dumps(hashes, indent=2) + "\n")
            repeat(apps, args.repeat)
        if args.proof:
            subprocess.run([sys.executable, str(HERE / "check_eof.py"),
                            *(a.with_name("Http11.dll") for a in apps.values())], check=True)
        if args.controls:
            controls(work, apps["utf8"])


if __name__ == "__main__":
    main()
