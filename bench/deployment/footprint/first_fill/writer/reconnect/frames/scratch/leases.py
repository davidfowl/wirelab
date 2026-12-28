"""Track only the saved line through the two GETs and disposal at every width."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .edit import PIN, edit

TRACKER = "bench/csharp/idle_buffers/input/Leases.cs.in"
POOL = "ArrayPool<byte>.Shared"


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"review {old}")
    return text.replace(old, new)


def instrument(tree, omit):
    edit(tree)
    wire = tree / "src/csharp/Wire.cs"
    source = wire.read_text()
    for call in ("Rent(\n            needed", "Return(prior,", "Return(splitLine,"):
        source = replace(source, POOL + "." + call, "Leases." + call)
    if omit:
        source = replace(source, "Leases.Return(prior, clearArray: true)",
                         "Leases.Return(prior, clearArray: false)")
    # The wrapper records omissions but always clears on actual return.
    anchor = "// One instance owns the unread bytes"
    wire.write_text(replace(source, anchor, (tree / TRACKER).read_text() + "\n" + anchor))
    lines = Path(__file__).with_name("lines").joinpath("Lines.cs.in").read_text()
    lines = replace(lines, "using var peer = new Lines();", """using var peer = new Lines();
        int leases = 0, growths = 0;""")
    lines = replace(lines, "peer.Repeat(1);", """peer.Repeat(1);
                    // A contiguous line fits if its CRLF fits the receive.
                    // Keep the same lease through the second request.
                    bool grows = split != 0 && width > 256;
                    leases += split == 0 ? (width > 8190 ? 1 : 0) : grows ? 2 : 1;
                    if (grows) growths++;
                    var observed = Leases.Sample(0);
                    if (observed != $"0 {leases} {leases} 0 0")
                    {
                        Console.WriteLine($"cut={split} width={width} {observed}");
                        Environment.ExitCode = 42;
                        return;
                    }""")
    lines = replace(lines, "foreach (var outcome", """Console.WriteLine($"{leases} returned, {growths} growths");
        foreach (var outcome""")
    (tree / "bench/csharp/Program.cs").write_text(lines)


def main():
    sources = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       "src/csharp", TRACKER, "bench/csharp/AllocationProbe.csproj",
                                       "bench/csharp/Exchange.cs"])
    for omit in (False, True):
        with TemporaryDirectory() as tmp:
            tree = Path(tmp)
            subprocess.run(["tar", "-xC", tree], input=sources, check=True)
            instrument(tree, omit)
            project = tree / "bench/csharp"
            subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                           cwd=project, check=True)
            result = subprocess.run(["dotnet", "bin/Release/net11.0/AllocationProbe.dll", "check"],
                                    cwd=project, capture_output=True, text=True, timeout=60)
            expected = (42, "cut=1 width=257 0 259 259 1 0") if omit else (0, "32256 returned, 15872 growths")
            if (result.returncode, result.stdout.strip()) != expected:
                raise ValueError(f"omit={omit}: {result.returncode} {result.stdout} {result.stderr}")
            print("omitted clear detected" if omit else "passed", result.stdout.strip())


if __name__ == "__main__":
    main()
