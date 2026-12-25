"""Apply small faults to a C# source file, one at a time, and list the ones no test catches.

A fault that survives is a missing test or code that does nothing. Uses only
checks that need no socket, so it can run beside other work.

    python evidence/mutate.py src/csharp/Server.cs --limit 200 --report evidence/mutation-server.csv
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import csv
import random
import re
import shutil
import subprocess
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ["simulation 500", "schedule 3000", "stream-schedule 3000", "request-line", "chunk-line", "field-names", "pipeline", "read-publication",
          "request-deadline", "response-deadline", "async-response", "response-writer", "write-lifetime", "body-lifetime",
          "server-handoff-lifetime", "retirement"]
# The second stage starts servers on fixed ports, so it runs on one worker and
# nothing else may use those ports meanwhile.
SOCKET_PARTS = ["tests", "conformance", "examples/csharp", "examples/client/csharp", "comparison/boundary/csharp"]
SOCKET_BUILDS = ["examples/csharp", "examples/client/csharp", "comparison/boundary/csharp"]
SOCKET_CHECKS = [["python", "-m", "tests.library.framing_edges", "csharp"],
                 ["python", "-m", "tests.library.consumers", "csharp"],
                 ["python", "-m", "tests.library.teardown", "csharp"],
                 ["python", "-m", "tests.library.idle_slots", "csharp"],
                 ["python", "conformance/suite.py", "conformance/project.json", "--servers-only", ".NET 11"],
                 ["python", "-m", "tests.library.deadlines", "csharp"]]
# Each pair is tried in both directions, only where the operator stands between spaces.
SWAPS = [(" < ", " <= "), (" > ", " >= "), (" == ", " != "), (" && ", " || "), (" + ", " - "), ("true", "false")]


def faults(text):
    """Every (line number, original line, changed line, kind)."""
    found = []
    for number, line in enumerate(text.split("\n"), 1):
        code = line.split("//")[0]
        stripped = code.strip()
        if not stripped or stripped.startswith(("using ", "[", "#", "namespace ", "///")):
            continue
        for a, b in SWAPS:
            for old, new in ((a, b), (b, a)):
                word = old.strip().isalpha()
                pattern = rf"\b{old}\b" if word else re.escape(old)
                for match in re.finditer(pattern, code):
                    # Leave generic brackets and lambdas alone.
                    if not word and ("=>" in code[max(0, match.start() - 1):match.end() + 1]):
                        continue
                    changed = line[:match.start()] + new + line[match.end():]
                    found.append((number, line, changed, f"{old.strip()} to {new.strip()}"))
        for match in re.finditer(r"(?<![\w.\"'])(\d+)(?![\w.\"'])", code):
            changed = line[:match.start()] + str(int(match[1]) + 1) + line[match.end():]
            found.append((number, line, changed, f"{match[1]} to {int(match[1]) + 1}"))
        # A whole statement that only calls something.
        if re.fullmatch(r"(await )?[\w.?!]+\([^;{}]*\);", stripped) and not stripped.startswith(("return", "throw")):
            found.append((number, line, line.replace(stripped, ";"), "statement removed"))
        if stripped.startswith("throw ") and stripped.endswith(";"):
            found.append((number, line, line.replace(stripped, ";"), "throw removed"))
    return found


class Worker:
    """One private copy of the sources. Builds are incremental within it."""
    def __init__(self, sockets=False):
        self.sockets = sockets
        self.tmp = tempfile.TemporaryDirectory()
        self.copy = Path(self.tmp.name) / "http11"
        parts = ["src/csharp", *SOCKET_PARTS] if sockets else ["src/csharp", "tests/library/csharp"]
        for part in parts:
            shutil.copytree(ROOT / part, self.copy / part, ignore=shutil.ignore_patterns("bin", "obj", "__pycache__"))
        for part in ROOT.glob("Directory.*"):
            shutil.copy(part, self.copy)

    def build(self):
        for project in ["tests/library/csharp", *(SOCKET_BUILDS if self.sockets else [])]:
            if subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v", "q", "--nologo"],
                              cwd=self.copy / project, text=True, capture_output=True, timeout=300).returncode:
                return False
        return True

    def test(self):
        """The first check that fails, or None."""
        dll = str(self.copy / "tests/library/csharp/bin/Release/net11.0/Checks.dll")
        for check in CHECKS:
            try:
                done = subprocess.run(["dotnet", dll, *check.split()], capture_output=True, timeout=60)
            except subprocess.TimeoutExpired:
                return check + " (hung)"
            if done.returncode:
                return check
        for check in SOCKET_CHECKS if self.sockets else []:
            try:
                done = subprocess.run(check, cwd=self.copy, capture_output=True, timeout=900)
            except subprocess.TimeoutExpired:
                return check[-1] + " (hung)"
            if done.returncode:
                return " ".join(check[1:3])
        return None

    def run(self, file, text, fault):
        number, old, new, kind = fault
        lines = text.split("\n")
        lines[number - 1] = new
        target = self.copy / file
        target.write_text("\n".join(lines))
        try:
            if not self.build():
                return "does not compile"
            return self.test() or "SURVIVED"
        finally:
            target.write_text(text)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file")
    parser.add_argument("--limit", type=int, default=0, help="try a random sample of this many faults")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--lines", default="", help="first-last, to limit the faults to part of the file")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--again", type=Path, help="retry only the survivors in this report")
    parser.add_argument("--sockets", action="store_true", help="also run the suites that start servers, on one worker")
    args = parser.parse_args()
    text = (ROOT / args.file).read_text()
    todo = faults(text)
    if args.lines:
        first, last = map(int, args.lines.split("-"))
        todo = [fault for fault in todo if first <= fault[0] <= last]
    if args.again:
        with args.again.open(newline="") as rows:
            kept = {(int(row["line"]), row["fault"]) for row in csv.DictReader(rows) if row["outcome"] == "SURVIVED"}
        todo = [fault for fault in todo if (fault[0], fault[3]) in kept]
    if args.sockets:
        args.workers = 1
    if args.limit and args.limit < len(todo):
        todo = sorted(random.Random(args.seed).sample(todo, args.limit))
    local = threading.local()

    def one(fault):
        if not hasattr(local, "worker"):
            local.worker = Worker(sockets=args.sockets)
            assert local.worker.build() and local.worker.test() is None, "the unchanged sources fail"
        return fault, local.worker.run(args.file, text, fault)

    rows = []
    with ThreadPoolExecutor(args.workers) as pool:
        for fault, outcome in pool.map(one, todo):
            rows.append((fault[0], fault[3], outcome, fault[1].strip()))
            if outcome == "SURVIVED":
                print(f"survived {args.file}:{fault[0]} {fault[3]}: {fault[1].strip()[:110]}", flush=True)
    valid = [row for row in rows if row[2] != "does not compile"]
    survived = [row for row in valid if row[2] == "SURVIVED"]
    print(f"{args.file}: {len(rows)} faults, {len(rows) - len(valid)} did not compile, "
          f"{len(valid) - len(survived)} caught, {len(survived)} survived")
    if args.report:
        with args.report.open("w", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(["line", "fault", "outcome", "source"])
            writer.writerows(rows)


if __name__ == "__main__":
    main()
