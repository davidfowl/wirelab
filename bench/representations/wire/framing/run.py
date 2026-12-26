"""Build in a temporary tree. Keep the project compiler and GC settings."""
import csv
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def driver(server):
    check = server.split("            if (servingRequest)\n                foreach (byte digit in line.Span)")
    if len(check) != 2:
        raise ValueError("review the server hex gate")
    gate = "foreach (byte digit in line.Span)" + check[1].split("            payloadLeft = Chunk(line.Span);")[0]
    if gate.count("IsAsciiHexDigit") != 1:
        raise ValueError("unexpected request check")
    line = server[server.index("    static (string Method, string Target, int Error) ParseRequestLine"):]
    line = line[:line.index("\n    }") + 6]
    target = "Encoding.ASCII.GetString(target)"
    if line.count(target) != 1:
        raise ValueError("request line conversion changed")
    literal = 'target.SequenceEqual("/"u8) ? "/" : ' + target
    probe = (HERE / "Probe.cs").read_text().replace("// CHECK_REQUEST_HEX", gate.strip())
    if literal in line:
        # The library now ships the literal. Generate the decoding control
        # instead, keeping the same labels and timing order as the old study.
        trial = line.replace("ParseRequestLine", "DecodedLine").replace(literal, target)
        probe = probe.replace("ParseRequestLine(", "DecodedLine(").replace("RootLine(", "ParseRequestLine(")
    else:
        trial = line.replace("ParseRequestLine", "RootLine").replace(target, literal)
    return probe.replace("    // ROOT_VARIANT", trial)


def build(out):
    out.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name in ("global.json", "Directory.Build.props"):
            shutil.copy(ROOT / name, work)
        lib = work / "src/csharp"
        shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
        project = lib / "Http11"
        (project / "Probe.cs").write_text(driver((lib / "Server.cs").read_text()))
        subprocess.run(["dotnet", "build", project, "-c", "Release", "-o", out, "-p:OutputType=Exe",
                        "-p:AllowUnsafeBlocks=false", "-p:UseSharedCompilation=false"], cwd=work, check=True)


def run(out):
    env = dict(os.environ, DOTNET_PROCESSOR_COUNT="1", DOTNET_TieredCompilation="0")
    cmd = ["dotnet", out / "Http11.dll"]
    jit = out / "jit.txt"
    if jit.exists():
        raise FileExistsError(jit)
    subprocess.run([*cmd, "check"], env=dict(env, DOTNET_JitDisasm="Wire:*",
                   DOTNET_JitStdOutFile=str(jit)), check=True)
    with (out / "sizes.csv").open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["method", "fullopts_bytes"])
        for name, size in re.findall(r"^; Assembly listing for method Wire:(\w+)\(.* \(FullOpts\)$"
                                     r"[\s\S]*?^; Total bytes of code (\d+)$", jit.read_text(), re.M):
            if name.endswith(("Chunk", "Line", "Separators")):
                writer.writerow([name, size])
    for name in ("first", "repeat"):
        with (out / (name + ".csv")).open("w") as raw:
            subprocess.run(cmd, env=env, stdout=raw, check=True)


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve()
    if sys.argv[2:] == ["build"]:
        build(path)
    else:
        run(path)
