"""One server-only source edit in temporary trees, plus a missed fragment control."""
from pathlib import Path
import shutil
import subprocess
import sys

from bench.csharp.early_tier.build import ROOT, change, compile_project
from bench.csharp.early_tier.run import HOST, digest, pins
from bench.scale.kestrel.dated.report import require

PIN = "f3472cbd1be213637c435a6aa5e552217e6d1bb4"
ARM = ("stock", "early", "dropped")
BEFORE = """    async ValueTask<ReadOnlyMemory<byte>> RequestLine(bool first)
    {
        try
        {
            return await LineBytes();"""
AFTER = """    ValueTask<ReadOnlyMemory<byte>> RequestLine(bool first)
    {
        var pending = LineBytes();
        return pending.IsCompletedSuccessfully ? pending : FinishLine(pending, first);
    }

    async ValueTask<ReadOnlyMemory<byte>> FinishLine(ValueTask<ReadOnlyMemory<byte>> pending, bool first)
    {
        try
        {
            return await pending;"""


def edit(text, arm):
    if arm == "stock":
        return text
    require(arm in ARM, "arm")
    replacement = AFTER
    if arm == "dropped":
        replacement = change(AFTER, ": FinishLine(pending, first);", ": new(default(ReadOnlyMemory<byte>));")
    return change(text, BEFORE, replacement)


def build(root):
    tree = root / "tree"
    tree.mkdir(parents=True)
    files = ["global.json", "Directory.Build.props", "src/csharp", "comparison/boundary/csharp",
             "tests/library/csharp/DispatchProbe.cs", "bench/csharp/chunk_lines/ChunkLineProbe.cs",
             "bench/csharp/AllocationProbe.csproj"]
    files += [p for p in subprocess.check_output(
        ["git", "ls-tree", "--name-only", PIN, "bench/csharp/"], cwd=ROOT, text=True
    ).splitlines() if p.endswith(".cs")]
    archive = subprocess.check_output(["git", "archive", PIN, *files], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    fixtures = tree / "bench/csharp"
    shutil.copy(tree / "tests/library/csharp/DispatchProbe.cs", fixtures)
    main = fixtures / "Program.cs"
    entry = 'if (args is [var dispatchPort, "--dispatch", var dispatchMode])'
    main.write_text(change(main.read_text(), 'if (args is ["--chunk-lines"])', entry +
                           ' { await DispatchProbe.Run(int.Parse(dispatchPort), dispatchMode); return; }\n' +
                           'if (args is ["--chunk-lines"])'))
    server = tree / "src/csharp/Server.cs"
    base = server.read_text()
    compile_project(tree / "comparison/boundary/csharp", root / "stock")
    compile_project(tree / "bench/csharp", root / "stock/check")
    for arm in ARM:
        server.write_text(edit(base, arm))
        target = root / arm
        if arm != "stock":
            compile_project(server.parent / "Http11", target)
            for name in HOST:
                shutil.copy(root / "stock" / name, target)
            shutil.copytree(root / "stock/check", target / "check")
            shutil.copy(target / "Http11.dll", target / "check")
        library = digest(target / "Http11.dll")
        require(library == digest(target / "check/Http11.dll"), "check assembly")
        print(arm, digest(server), library, digest(target / "check/AllocationProbe.dll"), flush=True)
    print(pins(root), flush=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
