"""Build a single .NET 11 host, then replace only Http11.dll in private copies."""
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess

from bench.dotnet.date.run import FORMAT, COPY

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent
PIN = "a1b4e4adfe96db886d646ab71fc611b3a6f87640"
FILES = ("Paired.dll", "Paired.runtimeconfig.json", "Paired.deps.json", "Http11.dll")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def change(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"expected one {old!r}")
    return text.replace(old, new)


def source(original, name):
    if name == "stock":
        return original
    helper = (HERE / "Stamp.cs.in").read_text()
    if name == "rollback":
        helper = change(helper, "snapshot.Second != second", "snapshot.Second < second")
    elif name in ("pause", "reread"):
        helper = change(helper, "static Stamp? last;", """static Stamp? last;
        internal static Action? Published { get; set; }""")
        publish = "System.Threading.Volatile.Write(ref last, snapshot);"
        helper = change(helper, publish, publish + "\n                Published?.Invoke();")
        if name == "reread":
            helper = change(helper, "snapshot.CopyTo(destination);",
                            "System.Threading.Volatile.Read(ref last)!.CopyTo(destination);")
    elif name != "shared":
        raise ValueError(name)
    entry = "        public void Start(int status, bool close)"
    return change(change(original, FORMAT, COPY), entry, helper + "\n" + entry)


def compile_project(project, dest):
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-v:q", "-o", dest], cwd=project, check=True, timeout=240)


def build(work, controls):
    work.mkdir()
    tree = work / "tree"
    tree.mkdir()
    paths = ["src/csharp", "global.json", "Directory.Build.props", "bench/paired/Program.cs",
             "bench/paired/Paired.csproj", "verification/error_writer"]
    archive = subprocess.check_output(["git", "archive", PIN, *paths], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    lib = tree / "src/csharp"
    path = lib / "ResponseBuffer.cs"
    original = path.read_text()
    compile_project(tree / "bench/paired", work / "stock")
    for name in (["shared", "pause", "reread", "rollback"] if controls else ["shared"]):
        path.write_text(source(original, name))
        compile_project(lib / "Http11", work / name)
        for file in FILES[:-1]:
            shutil.copy(work / "stock" / file, work / name)
        print(name, digest(path), digest(work / name / "Http11.dll"), flush=True)
    path.write_text(original)
    if controls:
        compile_project(tree / "verification/error_writer", work / "reader")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    build(args.directory.resolve(), args.controls)
