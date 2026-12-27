"""Capture or replay the active, idle and request comparisons as separate series."""
import argparse
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).parent


def suites():
    yield "active.run", "active/trials.jsonl", []
    for size in (100, 1000, 10000):
        yield "idle.run", f"idle/quiet{size}.jsonl", ["--size", str(size)]
    yield "idle.settle", "idle/settle.jsonl", []
    yield "requests.run", "requests/trials.jsonl", []


def module(name):
    return [sys.executable, "-u", "-m", "bench.scale." + name]


def capture(folder, go, nginx, hyper):
    folder.mkdir(parents=True, exist_ok=False)
    for name, path, options in suites():
        if name != "idle.settle":
            options.extend(["--hyper", hyper])
        out = folder / path
        out.parent.mkdir(exist_ok=True)
        print("Capturing", path, file=sys.stderr)
        with out.open("xb") as stream:
            subprocess.run([*module(name), "--go-origin", go, "--nginx", nginx, *options],
                           stdout=stream, check=True)


def replay(folder, *, legacy=False):
    request_data = folder / "requests/trials.jsonl"
    if not request_data.exists():
        request_data = request_data.with_suffix(".jsonl.gz")
    reports = [
        ("active.report", folder / "active/trials.jsonl"),
        ("idle.report", *(folder / path for name, path, _ in suites() if name == "idle.run")),
        ("idle.settle", "--read", folder / "idle/settle.jsonl"),
        ("requests.report", request_data),
    ]
    failed = []
    for name, *args in reports:
        print(name, flush=True)
        if name != "idle.settle" and not legacy:
            args.append("--with-hyper")
        if subprocess.run([*module(name), *args]).returncode:
            failed.append(name)
    if failed:
        raise SystemExit("Failed comparisons: " + ", ".join(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--capture", type=Path, help="new directory for five live rounds per series")
    mode.add_argument("--replay", type=Path, help="existing directory with Hyper")
    parser.add_argument("--go-origin", type=Path)
    parser.add_argument("--nginx", type=Path)
    parser.add_argument("--hyper", type=Path)
    parser.add_argument("--legacy", action="store_true", help="replay the original nine-entry schedule")
    args = parser.parse_args()
    if args.capture:
        if args.legacy or not all(p and p.is_file() for p in (args.go_origin, args.nginx, args.hyper)):
            parser.error("capture requires --go-origin, --nginx and --hyper binaries")
        capture(args.capture, args.go_origin, args.nginx, args.hyper)
    folder = args.capture or args.replay
    replay(folder or HERE, legacy=args.legacy or folder is None)
