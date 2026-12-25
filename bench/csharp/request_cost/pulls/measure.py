"""Separate clock observation counts from timed uploads. Use an empty work directory."""
import argparse
import csv
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from run import BIN, PROBE, build, digest, launch, prepare_probe, replace

WIDTHS = (0, 8192, 1024, 256)
OFFSETS = (0, 1, 3, 2)
TRIALS = {"default": 32, "off": 16}
BUILDS = ("signal", "clock", "signal2", "clock2")
GROUPS = 8


def prepare(folder):
    prepare_probe(folder)
    shutil.copyfile(HERE.parent / "steady/Interval.cs.in", folder / "Interval.cs")
    path = folder / "ReuseProbe.cs"
    source, tail = path.read_text().split("            Sample(false, 16);")
    if "Sample(pull, rounds / 16);" not in tail:
        raise ValueError("Expected the reuse benchmark")
    source = replace(source, "int cursor, replies;", "int cursor, replies, width;")
    source = replace(source, "body.ReadAsync(destination)", "body.ReadAsync(destination.AsMemory(0, width))")
    source = replace(source, '        Console.WriteLine("bytes,framing,trial,mode,requests,managed_bytes,cpu_ticks,wall_ticks");', "")
    path.write_text(source + (HERE / "Trials.cs.in").read_text())


def instrument(root, name):
    # The timed build and its output directories are never edited. Collect counts
    # synchronously with a second application/library pair in a private copy.
    path = root / PROBE / "ReuseProbe.cs"
    text = replace(path.read_text(), "cursor += n;", "cursor += n; Counters.Reads++;")
    text = replace(text, "count += n;", "count += n; Counters.Data++;")
    text = replace(text, "if (count != size", "Counters.End++; if (count != size")
    path.write_text("#define COUNTS\n" + text)
    server = root / "src/csharp/Server.cs"
    source = server.read_text()
    if "Stopwatch.GetElapsedTime(bodyStart)" in source:
        source = replace(source, "bodyStart = Stopwatch.GetTimestamp();",
                         "bodyStart = Stopwatch.GetTimestamp(); Counters.Starts++;")
        source = replace(source, "=> elapsed < limit;", "{ Counters.Elapsed++; return elapsed < limit; }")
    elif "Stopwatch." in source:
        raise ValueError("Recheck library clock sites")
    server.write_text(source + """
public static class Counters
{
    public static int Data, End, Reads, Starts, Elapsed;
    public static void Reset() => Data = End = Reads = Starts = Elapsed = 0;
}
""")
    subprocess.run(["dotnet", "build", PROBE, "-c", "Release", "-v:q", "--disable-build-servers"],
                   cwd=root, check=True, timeout=180)
    shutil.copytree(root / PROBE / BIN, root / "out")


def counts(work, builds=BUILDS):
    controls = work / "counts"
    for name in builds[:2]:
        root = controls / name
        for path in (PROBE, Path("src/csharp")):
            source = work / ("base" if path == PROBE else name) / path
            shutil.copytree(source, root / path, ignore=shutil.ignore_patterns("bin", "obj"))
        shutil.copy(work / name / "global.json", root)
        instrument(root, name)
        for file in ("Http11.dll", "AllocationProbe.dll"):
            if digest(root / "out" / file) == digest(work / name / "out" / file):
                raise ValueError("Missing counter build")
        for row in launch(controls, name, "off", 16):
            yield dict(build=name, **row)


def read_counts(path, builds=BUILDS, expected_clock=None):
    with path.open() as file:
        rows = list(csv.DictReader(file))
    pulls = {}
    expected = [(name, width) for name in builds[:2] for width in WIDTHS]
    for row, (name, width) in zip(rows, expected, strict=True):
        if (row["build"], int(row["width"]), int(row["requests"])) != (name, width, 16):
            raise ValueError(row)
        # 8 KiB transport reads. The head displaces the last few bytes
        # into one more read, whatever slice size the application chooses.
        data = 65536 // width + 1 if width else 0
        if expected_clock is None:
            starts = int(name == "clock")
            elapsed = starts * (2 * data + 2 if width else 1)
        else:
            starts, elapsed = expected_clock(name, data)
        counts = [data, int(bool(width)), 9, starts, elapsed]
        keys = ("data_pulls", "end_pulls", "transport_reads", "starts", "elapsed")
        if [int(row[key]) for key in keys] != [16 * n for n in counts]:
            raise ValueError(row)
        pulls[width] = int(row["data_pulls"]) // 16
    return pulls


def schedule(builds=BUILDS):
    for group in range(1, GROUPS + 1):
        for tier in (("default", "off") if group % 2 else ("off", "default")):
            for position, offset in enumerate(OFFSETS, 1):
                yield group, tier, position, builds[(group - 1 + offset) % 4]


def samples(work, builds=BUILDS):
    for group, tier, position, name in schedule(builds):
        rows = launch(work, name.removesuffix("2"), tier, 16)
        if len(rows) != 4 * TRIALS[tier]:
            raise ValueError("Incomplete process")
        for row in rows:
            yield dict(group=group, tier=tier, position=position, build=name, **row)
        print(group, tier, position, name, flush=True)


def save(path, rows):
    with path.open("x") as file:
        writer = None
        for row in rows:
            if writer is None:
                writer = csv.DictWriter(file, fieldnames=list(row), lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            file.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    work = parser.parse_args().work.resolve()
    work.mkdir()
    build(work, prepare)
    save(work / "counts.csv", counts(work))
    print(read_counts(work / "counts.csv"), flush=True)
    save(work / "samples.csv", samples(work))
