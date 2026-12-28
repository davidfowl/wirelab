"""Count the input and fallback leases separately across both GETs at each width."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..scratch.leases import POOL, TRACKER, replace
from .edit import PIN, edit


def instrument(tree, arm):
    if arm != "stock":
        edit(tree)
    wire = tree / "src/csharp/Wire.cs"
    source = wire.read_text()
    tracker = (tree / TRACKER).read_text()
    anchor = "// One instance owns the unread bytes"
    for name, limit, buffer in (("InputLeases", "ReadBufferBytes", "input"),
                                ("SplitLeases", "LineBytes", "splitLine")):
        rent = f".Rent(Http11.Limits.{limit})"
        matches = 1 if buffer == "input" else (2 if arm == "stock" else 3)
        if source.count(POOL + rent) != matches:
            raise ValueError(f"review {buffer} rents")
        source = source.replace(POOL + rent, name + rent)
        clear = "false" if buffer == "splitLine" and arm == "omit" else "true"
        source = replace(source, f"{POOL}.Return({buffer}, clearArray: true)",
                         f"{name}.Return({buffer}, clearArray: {clear})")
        # Record omissions, but the diagnostic pool always clears on return.
        source = replace(source, anchor, tracker.replace("class Leases", "class " + name) + "\n" + anchor)
    wire.write_text(source)

    lines = (Path(__file__).parents[1] / "scratch/lines/Lines.cs.in").read_text()
    lines = replace(lines, "using var peer = new Lines();", """using var peer = new Lines();
        int inputs = 0, saved = 0;""")
    # Stock needs extra storage whenever CRLF and content do not fit together.
    # The candidate falls back only when content itself fills the entire window.
    need = "split != 0 || width > 8190" if arm == "stock" else "width == 8192"
    lines = replace(lines, "peer.Repeat(1);", """peer.Repeat(1);
                    inputs++;
                    if (NEED) saved++;
                    var input = InputLeases.Sample(0);
                    var line = SplitLeases.Sample(0);
                    if (input != $"0 {inputs} {inputs} 0 0" || line != $"0 {saved} {saved} 0 0")
                    {
                        Console.WriteLine($"cut={split} width={width} input={input} split={line}");
                        Environment.ExitCode = 42;
                        return;
                    }""".replace("NEED", need))
    lines = replace(lines, "foreach (var outcome", """Console.WriteLine($"{inputs} inputs, {saved} saved lines");
        foreach (var outcome""")
    (tree / "bench/csharp/Program.cs").write_text(lines)


def main():
    sources = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       "src/csharp", TRACKER, "bench/csharp/AllocationProbe.csproj",
                                       "bench/csharp/Exchange.cs"])
    for arm, expected in (
        ("stock", (0, "24573 inputs, 16384 saved lines")),
        ("window", (0, "24573 inputs, 3 saved lines")),
        ("omit", (42, "cut=0 width=8192 input=0 8191 8191 0 0 split=0 1 1 1 0")),
    ):
        with TemporaryDirectory() as tmp:
            tree = Path(tmp)
            subprocess.run(["tar", "-xC", tree], input=sources, check=True)
            instrument(tree, arm)
            project = tree / "bench/csharp"
            subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                           cwd=project, check=True)
            result = subprocess.run(["dotnet", "bin/Release/net11.0/AllocationProbe.dll", "check"],
                                    cwd=project, capture_output=True, text=True, timeout=60)
            if (result.returncode, result.stdout.strip()) != expected:
                raise ValueError(f"{arm}: {result.returncode} {result.stdout} {result.stderr}")
            print(arm, result.stdout.strip(), flush=True)


if __name__ == "__main__":
    main()
