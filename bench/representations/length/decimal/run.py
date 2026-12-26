"""Build exact Count bodies and generated direct-call loops in a temporary project."""
import argparse
import csv
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
BEFORE = "004050a13edd9f15f272604020a8811f1b44d499"
AFTER = "fdaa3b092a8be8a9c3bc27797d6dd053929dd8c4"


def count(revision, name):
    def source(file):
        return subprocess.check_output(["git", "show", f"{revision}:src/csharp/{file}"], cwd=ROOT, text=True)
    if "const int BodyBytes = 16 * 1024 * 1024;" not in source("ServerOptions.cs"):
        raise ValueError("Unexpected body cap")
    text = source("Server.cs")
    start = text.index("    static int Count(string s)")
    end = text.index("\n    }", start) + len("\n    }")
    return text[start:end].replace("Count", name)


def generate():
    calls = {"OriginalString": "Original(x.Text)",
             "DecodeString": "Original(Encoding.Latin1.GetString(x.Bytes.AsSpan()))",
             "CurrentChar": "Current(x.Text)", "CurrentByte": "Current<byte>(x.Bytes)"}
    for name in ("Suffix", "Bounded", "Single", "Compact", "Guarded"):
        calls[name + "Char"] = name + "<char>(x.Text)"
        calls[name + "Byte"] = name + "<byte>(x.Bytes)"
    yield "using System.Text;\nstatic partial class Trial\n{"
    yield count(BEFORE, "Original")
    yield count(AFTER, "Current")
    yield "    static readonly (string, Func<Input[], int, long>)[] Readers = ["
    for name in calls:
        yield f'        ("{name}", Loop{name}),'
    yield "    ];"
    for name, call in calls.items():
        yield f"""    static long Loop{name}(Input[] inputs, int count)
    {{
        long sum = 0;
        for (int i = 0; i < count; i++)
        {{
            var x = inputs[i & (inputs.Length - 1)];
            sum += {call};
        }}
        return sum;
    }}"""
    yield "}"


def sizes(listing):
    lines = re.findall(r"^; Assembly listing for method Trial:(\w+(?:\[\w+\])?)\(.* \(FullOpts\)$"
                       r"[\s\S]*?^; Total bytes of code (\d+)$", listing, re.MULTILINE)
    names = ["Original", "Invalid", "Oversized"] + [
        f"{name}[{kind}]" for name in ("Current", "Suffix", "Bounded", "Single", "Compact", "Significant",
                                      "Guarded", "LongOrEmpty")
        for kind in ("char", "byte")]
    for name in names:
        size, = [size for method, size in lines if method == name]
        yield name, int(size)


def save_samples(lines, path):
    # Store one row per workload and reader, preserving all timed samples.
    rows = list(csv.DictReader(lines))
    modes = list(dict.fromkeys(row["mode"] for row in rows))
    rounds = len(modes)
    groups = {}
    for row in rows:
        group = groups.setdefault((row["case"], row["mode"]), [])
        if int(row["round"]) != len(group) or modes[(len(group) + int(row["order"])) % rounds] != row["mode"]:
            raise ValueError("Unexpected run order")
        group.append(row)
    with path.open("w", newline="") as target:
        writer = csv.writer(target, lineterminator="\n")
        times = ("process_ns", "elapsed_ns")
        writer.writerow(["case", "mode", "iterations", "checksum", "allocated_bytes",
                         *(f"{key}_{i}" for key in times for i in range(rounds))])
        for (case, mode), group in groups.items():
            if len(group) != rounds:
                raise ValueError("Incomplete rotation")
            fixed, = {(r["iterations"], r["checksum"], r["allocated_bytes"]) for r in group}
            writer.writerow([case, mode, *fixed, *(r[key] for key in times for r in group)])


def run(out):
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(ROOT / "global.json", work)
        shutil.copy(HERE / "Trial.cs", work)
        (work / "Generated.cs").write_text("\n".join(generate()))
        (work / "Trial.csproj").write_text("""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net11.0</TargetFramework>
    <OutputType>Exe</OutputType>
    <ImplicitUsings>enable</ImplicitUsings>
    <NuGetAudit>false</NuGetAudit>
  </PropertyGroup>
</Project>""")
        env = dict(os.environ, DOTNET_TieredCompilation="0")
        subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"], cwd=work, check=True)
        command = ["dotnet", "bin/Release/net11.0/Trial.dll"]
        listing = work / "jit.txt"
        disasm = dict(env, DOTNET_JitDisasm="Trial:*", DOTNET_JitStdOutFile=str(listing))
        subprocess.run(command + ["check"], cwd=work, env=disasm, check=True)
        with (out / "sizes.csv").open("w", newline="") as target:
            writer = csv.writer(target, lineterminator="\n")
            writer.writerow(("method", "fullopts_bytes"))
            writer.writerows(sizes(listing.read_text()))
        for direction in ("forward", "reverse"):
            raw = subprocess.check_output(command + [direction], cwd=work, env=env, text=True)
            save_samples(raw.splitlines(), out / (direction + ".csv"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    run(parser.parse_args().out)
