"""Compare request readers with one 64 KiB probe and three pinned libraries."""
import argparse
import csv
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[3]
PROBE = Path("bench/csharp")
BIN = Path("bin/Release/net11.0")
REVISIONS = {
    "base": "1e46568893b671f216a7ae3a4617cd5d828f0694",
    "signal": "c1c3f1214bf23da7ded8abf695d38ae1e62b7e21",
    "clock": "b0b11ad9f4cc09231e260c46a7a728ffb7aec565",
}


def order(group):
    # Williams design. Every build runs in each position and follows each
    # other build once per four groups. The repeat uses the same file.
    names = ("base", "signal", "repeat", "clock")
    return [names[(group + i) % 4] for i in (0, 1, 3, 2)]


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected benchmark source for {old!r}")
    return text.replace(old, new)


def prepare_probe(folder):
    # The original first case is the workload from #21. Skip unrelated sizes.
    path = folder / "RequestProbe.cs"
    text = replace(path.read_text(), "65536, 1048576", "65536")
    text = replace(text, "false, true", "false")
    path.write_text(text)
    # Compile a separate reuse control. Present the next identical request
    # only after validating the preceding response. Keep bytes/trial fixed.
    reuse = text.replace("RequestProbe", "ReuseProbe")
    reuse = replace(reuse, "MaxRequests = 1", "MaxRequests = 16")
    reuse = replace(reuse, "++replies != 1", "++replies > 16")
    reuse = replace(reuse, "ResponseFields(buffer.Span, true)", "ResponseFields(buffer.Span, replies == 16)")
    reuse = replace(reuse, "return ValueTask.CompletedTask;", "cursor = 0;\n        return ValueTask.CompletedTask;")
    reuse = replace(reuse, "peer.replies != 1", "peer.replies != 16")
    reuse = replace(reuse, "Sample(pull, rounds);", "Sample(pull, rounds / 16);")
    (folder / "ReuseProbe.cs").write_text(reuse)
    main = folder / "Program.cs"
    main.write_text(replace(main.read_text(), "    RequestProbe.Run();",
                            '    if (Environment.GetEnvironmentVariable("REUSE") == "16") ReuseProbe.Run();\n'
                            '    else RequestProbe.Run();'))


def build(work, prepare=prepare_probe, revisions=REVISIONS, *, prepare_library=None):
    for name, revision in revisions.items():
        root = work / name
        root.mkdir()
        paths = ["global.json", "src/csharp"]
        if name == "base":
            paths.append(str(PROBE))
        archive = subprocess.check_output(["git", "archive", revision, *paths], cwd=ROOT)
        subprocess.run(["tar", "-x", "-C", root], input=archive, check=True)
        if prepare_library:
            prepare_library(name, root / "src/csharp")
        if name == "base":
            prepare(root / PROBE)
        project = PROBE if name == "base" else Path("src/csharp/Http11")
        subprocess.run(["dotnet", "build", project, "-c", "Release", "-v:q", "--disable-build-servers"],
                       cwd=root, check=True, timeout=180)
        output = root / "out"
        shutil.copytree(work / "base" / PROBE / BIN, output)
        if name != "base":
            shutil.copy(root / project / BIN / "Http11.dll", output)
        print(name, revision, digest(output / "Http11.dll"), flush=True)
    for file in ("AllocationProbe.dll", "AllocationProbe.runtimeconfig.json", "AllocationProbe.deps.json"):
        hashes = {digest(work / n / "out" / file) for n in revisions}
        if len(hashes) != 1:
            raise ValueError(f"Unexpected change to {file}")
        print(file, hashes.pop(), flush=True)
    if len({digest(work / n / "out/Http11.dll") for n in revisions}) != len(revisions):
        raise ValueError("Missing library variant")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def launch(work, label, tier, batch, listing=None):
    output = work / ("signal" if label == "repeat" else label) / "out"
    env = dict(os.environ, REUSE=str(batch))
    for key in ("DOTNET_TieredCompilation", "COMPlus_TieredCompilation"):
        env.pop(key, None)
    if tier == "off":
        env["DOTNET_TieredCompilation"] = "0"
    if listing:
        env.update(DOTNET_JitDisasm="*MoveNext*", DOTNET_JitStdOutFile=str(listing))
    data = subprocess.check_output(["dotnet", "AllocationProbe.dll", "--request-bodies"],
                                   cwd=output, env=env, text=True, timeout=120)
    return list(csv.DictReader(io.StringIO(data)))


def execute(work, label, tier, batch, listing=None):
    rows = launch(work, label, tier, batch, listing)
    expected = {(str(t), mode) for t in range(1, 6) for mode in ("reader", "buffered")}
    if len(rows) != 10 or {(r["trial"], r["mode"]) for r in rows} != expected:
        raise ValueError("Expected five trials for each handler")
    for row in rows:
        if (row["bytes"], row["framing"], row["requests"]) != ("65536", "fixed", "4096"):
            raise ValueError(row)
    return rows


def samples(work, groups):
    for batch, count in ((1, groups), (16, 4)):
        for group in range(count):
            # Alternate which tiering regime starts the group.
            tiers = ("default", "off") if group % 2 == 0 else ("off", "default")
            for tier in tiers:
                for position, name in enumerate(order(group), 1):
                    for row in execute(work, name, tier, batch):
                        yield dict(batch=batch, group=group+1, tier=tier, position=position, build=name, **row)
                print(f"{batch} requests/connection, group {group+1}, {tier}", flush=True)


def measure(work, output, groups):
    with output.open("x") as file:
        writer = None
        for row in samples(work, groups):
            if writer is None:
                writer = csv.DictWriter(file, fieldnames=list(row), lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            file.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="new or empty directory for isolated builds")
    parser.add_argument("output", type=Path, help="new CSV file for raw samples")
    parser.add_argument("--groups", type=int, default=8)
    args = parser.parse_args()
    if args.groups < 4 or args.groups % 4:
        parser.error("use a positive multiple of four groups")
    args.work.mkdir(exist_ok=True)
    build(args.work)
    measure(args.work, args.output, args.groups)
