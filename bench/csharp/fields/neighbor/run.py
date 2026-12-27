"""Specialize the pinned four-copy timing host for the complete collection."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

from .build import HERE, ARMS, change, digest


def run(work):
    stock = work / "stock/Http11.dll"
    arm_pins = (work / "builds.txt").read_text().splitlines()
    for arm, pin in zip(ARMS, arm_pins, strict=True):
        if (pin.split()[0], pin.split()[2]) != (arm, digest(work / arm / "Http11.dll")):
            raise ValueError("build changed")
    fixtures = work / "tree/bench/csharp"
    host = fixtures / "buffered_head/cost"
    program = host / "Cost.cs.in"
    src = program.read_text()
    src = src[:src.index("        var lines =")] + (HERE / "Fixture.cs.in").read_text() + src[src.index("        return (Read, wire);"):]
    src = change(src, '"line mismatch"', '"field mismatch"')
    src = change(src, '"many", "wide"', '"distinct", "many", "wide"')
    program.write_text(change(src, '"wide", "many"', '"wide", "many", "distinct"'))
    exchange = fixtures / "Exchange.cs"
    src = change(exchange.read_text(), '        if (!scans) yield break;',
                 '''        yield return new("distinct", 50, 8, 8192, path, "unique", label);
        if (!scans) yield break;''')
    src = change(src, 'readonly string normalized = key.ToLowerInvariant();', '''readonly string[] expectedNames =
        Enumerable.Range(0, fields).Select(i => key == "unique" ? $"x-p{i:00}" : key.ToLowerInvariant()).ToArray();''')
    src = change(src, 'Enumerable.Repeat($"{key}: {new string(\'a\', width)}\\r\\n", fields)',
                 '''Enumerable.Range(0, fields).Select(i => $"{(key == "unique" ? $"X-P{i:00}" : key)}: {new string('a', width)}\\r\\n")''')
    exchange.write_text(change(src, 'new HttpField(normalized, value)', 'new HttpField(expectedNames[i - 1], value)'))
    for project in (HERE / "checks", host):
        subprocess.run(["dotnet", "build", project, "-c", "Release", "--disable-build-servers",
                        "-v:q", "-o", work / "runner", f"-p:StockPath={stock}"], check=True)
    runner = work / "runner"
    for arm in ARMS:
        shutil.copy(work / arm / "Http11.dll", runner)
        result = subprocess.run(["dotnet", runner / "NeighborChecks.dll"], text=True,
                                capture_output=True, timeout=30)
        if arm == "length":
            if result.returncode == 0 or "Request 0 field 4" not in result.stderr:
                raise ValueError(result.stderr)
            print("length-only mismatch caught")
        elif result.returncode:
            raise ValueError(result.stderr)
        else:
            print(arm, result.stdout.strip())
    for mode in ("control", "forward", "reverse"):
        with (work / f"{mode}.csv").open("x") as stream:
            subprocess.run(["dotnet", runner / "Cost.dll", stock, work / "neighbor/Http11.dll", mode],
                           stdout=stream, env=dict(os.environ, DOTNET_TieredCompilation="0"), check=True, timeout=180)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
