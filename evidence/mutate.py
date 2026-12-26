"""Apply small faults to a C# source file, one at a time, and list the ones no test catches.

A fault that survives is a missing test or code that does nothing. There are
three stages. Each later stage retries only the survivors of the one before.

    # 1. The C# checks that drive the library in process.
    python evidence/mutate.py src/csharp/Server.cs --report evidence/mutation/server-socket-free.csv
    # 2. The fast public tests and the differential fuzzer against the C# example.
    python evidence/mutate.py src/csharp/Server.cs --again evidence/mutation/server-socket-free.csv \
        --sockets --report evidence/mutation/server-sockets.csv
    # 3. Cases added because of stage 2, the switch tests, and the slow suites.
    python evidence/mutate.py src/csharp/Server.cs --again evidence/mutation/server-sockets.csv \
        --slow --report evidence/mutation/server-slow.csv

Every check runs in a private network namespace, so the fixed test ports
cannot collide with other work on the machine. That needs root on Linux.
A report is written row by row. `--resume` skips the rows already in it.
The second stage needs `examples/blood/hello` and a Rattle `hello` (or
BLOOD_EXAMPLE and RATTLE_EXAMPLE), because the fuzzer compares the three.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import csv
import difflib
import hashlib
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
DLL = "tests/library/csharp/bin/Release/net11.0/Checks.dll"
# Stage 1. Each entry is the arguments of one check in tests/library/csharp.
CHECKS = ["simulation 500", "chunk-line", "request-line", "span-checks", "server-handoff-lifetime", "schedule 3000", "stream-schedule 3000",
          "exchange-schedule 1000", "field-names", "pipeline", "read-publication", "request-deadline", "async-response",
          "response-writer", "write-lifetime", "body-lifetime", "retirement", "early-hints", "request-body", "producer-close",
          "client", "close-delimited", "listener-stop", "response-edges", "metrics", "body-budget", "response-deadline"]
# Stage 2. The fast public tests, cheapest first, then the fuzzer. (module arguments, seconds allowed)
PUBLIC = ["framing_edges", "consumers", "teardown", "legacy", "response_injection", "address_limit", "response_fields",
          "targets", "upgrade_required", "boundaries", "handlers", "early_hints", "response_limits", "chunk_metadata", "startup",
          "response_trailers", "rfc9112", "cve_public", "body_budget", "duplex"]
SOCKET_CHECKS = [(["python3", "-m", f"tests.library.{name}", ".NET 11" if name == "body_budget" else "csharp"], 60) for name in PUBLIC]
# The fuzzer compares the three servers once, on the unchanged sources. Each fault is then held
# against the replies the unchanged server gave to the same 4000 inputs. The three agreed on
# those, so a different reply is also a difference between the servers. This takes seconds.
FUZZ = ["python3", "-m", "tests.fuzz.differential"]
SOCKET_CHECKS.append(([*FUZZ, "csharp", "--against", "../replies.json"], 120))
# The switch and early refusal paths that only the test fixture in src/csharp/Program.cs reaches.
# These tests start the Blood and Rattle fixtures too, so build `src/blood/wire` and point
# RATTLE_EXE at a Rattle `wire`. comparison/kestrel must be built as well.
FIXTURE = ["direct_checks", "server.condition_checks", "server.invitation_checks", "server.method_checks", "server.drain_checks",
           "streaming.handoff_checks", "streaming.upgrade_checks", "streaming.interrupted_checks", "streaming.stream_boundary_checks"]
BUILT = ["src/blood/wire", "comparison/kestrel/bin"]
# Stage 3. About two minutes for a fault that survives all of it. First the checks that got a
# case because of a survivor of stage 2. The idle slot test measures milliseconds and can fail
# on a busy machine, so it is here and not in stage 2.
SLOW_CHECKS = [(["dotnet", DLL, "close-delimited"], 60), (["dotnet", DLL, "listener-stop"], 60), (["dotnet", DLL, "chunk-line"], 60),
               (["python3", "-m", "tests.library.framing_edges", "csharp"], 60),
               (["dotnet", "tests/server/upgrade/bin/Release/net11.0/Upgrade.dll"], 60),
               *[(["python3", "-m", f"tests.{name}"], 60) for name in FIXTURE],
               (["python3", "conformance/suite.py", "conformance/project.json", "--servers-only", ".NET 11"], 600),
               (["python3", "-m", "tests.library.idle_slots", "csharp"], 120),
               (["python3", "-m", "tests.library.deadlines", "csharp"], 240)]
PARTS = ["src/csharp", "tests", "conformance", "examples/csharp", "examples/client/csharp", "comparison/boundary"]
LIBRARY = "src/csharp/Http11"
# Programs that load the library. The first two serve stages 1 and 2. The third stage needs all of them.
CONSUMERS = ["tests/library/csharp", "examples/csharp", "examples/client/csharp", "comparison/boundary/csharp", "tests/server/upgrade", "src/csharp"]
# Each pair is tried in both directions, only where the operator stands between spaces.
SWAPS = [(" < ", " <= "), (" > ", " >= "), (" == ", " != "), (" && ", " || "), (" + ", " - "), ("true", "false")]
FIELDS = ["line", "column", "fault", "outcome", "source"]
# The unchanged copy failed the check too, three times. `--resume` tries the fault again.
UNMEASURED = "not measured"


def faults(text):
    """Every (line number, original line, changed line, kind, column)."""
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
                    found.append((number, line, changed, f"{old.strip()} to {new.strip()}", match.start()))
        for match in re.finditer(r"(?<![\w.\"'])(\d+)(?![\w.\"'])", code):
            changed = line[:match.start()] + str(int(match[1]) + 1) + line[match.end():]
            found.append((number, line, changed, f"{match[1]} to {int(match[1]) + 1}", match.start()))
        # A whole statement that only calls something.
        if re.fullmatch(r"(await )?[\w.?!]+\([^;{}]*\);", stripped) and not stripped.startswith(("return", "throw")):
            found.append((number, line, line.replace(stripped, ";"), "statement removed", 0))
        if stripped.startswith("throw ") and stripped.endswith(";"):
            found.append((number, line, line.replace(stripped, ";"), "throw removed", 0))
    return found


def run(command, cwd, seconds):
    """Run in a private network namespace. Return the exit code, or None if it ran out of time."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               BLOOD_EXAMPLE=os.environ.get("BLOOD_EXAMPLE", str(ROOT / "examples/blood/hello")),
               RATTLE_EXE=os.environ.get("RATTLE_EXE", str(ROOT / "src/rattle/bazel-bin/wire")),
               RATTLE_EXAMPLE=os.environ.get("RATTLE_EXAMPLE", str(ROOT / "src/rattle/bazel-bin/hello")))
    proc = subprocess.Popen([sys.executable, str(ROOT / "tools/netns.py"), *command], cwd=cwd, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        return proc.wait(seconds)
    except subprocess.TimeoutExpired:
        return None
    finally:
        # A failed test can leave its server running. Nothing in the group may outlive the check.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


class Worker:
    """One private copy of the sources. Builds are incremental within it."""
    def __init__(self, stage):
        self.stage = stage
        self.tmp = tempfile.TemporaryDirectory()
        self.copy = Path(self.tmp.name) / "http11"
        for part in PARTS:
            shutil.copytree(ROOT / part, self.copy / part, ignore=shutil.ignore_patterns("bin", "obj", "__pycache__"))
        for part in BUILT if stage == 3 else []:
            (self.copy / part).parent.mkdir(parents=True, exist_ok=True)
            (self.copy / part).symlink_to(ROOT / part)
        self.consumers = CONSUMERS if stage == 3 else CONSUMERS[:stage]
        self.surface, self.stale = None, False
        # Build once through the project files and note the compiler command. Each fault then
        # runs only the compiler, which costs a fraction of a project build.
        noted = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v", "n", "--nologo", "-m:1"],
                               cwd=self.copy / LIBRARY, text=True, capture_output=True, timeout=1200)
        # The analyzers take half the time and do not change the output, so they are left out.
        self.compiler = next([word for word in line.split() if not word.startswith("/analyzer:")]
                             for line in noted.stdout.splitlines() if "/csc /noconfig " in line)
        assert self.build() is True, "the unchanged sources do not build"
        self.surface = self.reference()
        # A second copy that stays unchanged. A check that fails is tried there before the failure counts.
        self.base = Path(self.tmp.name) / "unchanged"
        shutil.copytree(self.copy, self.base, symlinks=True)
        if stage == 2:
            assert run([*FUZZ, "csharp", "--seed", "1", "--cases", "4000", "--record", "../replies.json"], self.base, 300) == 0

    def dotnet(self, project):
        for attempt in range(2):
            done = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v", "q", "--nologo", "-m:1"],
                                  cwd=self.copy / project, text=True, capture_output=True, timeout=1200)
            if not done.returncode:
                return True
            if "error CS" in done.stdout:
                return False
        # Not a compiler error. The machine may be out of memory. Do not record it as a fault outcome.
        raise RuntimeError(f"build of {project} failed without a compiler error:\n{done.stdout[-2000:]}{done.stderr[-2000:]}")

    def reference(self):
        """A hash of what the library shows to the programs that load it."""
        return hashlib.sha256((self.copy / LIBRARY / "obj/Release/net11.0/refint/Http11.dll").read_bytes()).hexdigest()

    def compile(self):
        for attempt in range(2):
            done = subprocess.run(self.compiler, cwd=self.copy / LIBRARY, text=True, capture_output=True, timeout=1200)
            if not done.returncode:
                return True
            if "error CS" in done.stdout:
                return False
        raise RuntimeError(f"the compiler failed without a compiler error:\n{done.stdout[-2000:]}{done.stderr[-2000:]}")

    def build(self):
        if self.surface is None:
            return all(self.dotnet(project) for project in self.consumers)
        if not self.compile():
            return False
        changed = self.reference() != self.surface
        if changed or self.stale:
            # A constant or a signature changed, or changed back. The programs must be compiled again.
            self.stale = changed
            return all(self.dotnet(project) for project in self.consumers)
        # Only method bodies changed. A full build would copy the library and compile nothing else.
        for project in self.consumers:
            shutil.copy(self.copy / LIBRARY / "obj/Release/net11.0/Http11.dll", self.copy / project / "bin/Release/net11.0/Http11.dll")
        return True

    def checks(self):
        if self.stage == 1:
            return [(["dotnet", DLL, *check.split()], 60, check) for check in CHECKS]
        chosen = SOCKET_CHECKS if self.stage == 2 else SLOW_CHECKS
        return [(command, seconds, " ".join(command[2:4]) if command[1] == "-m" else command[-1] if command[0] == "dotnet" else "conformance " + command[-1])
                for command, seconds in chosen]

    def test(self):
        """The first check that fails twice while the unchanged copy passes it twice, or None."""
        for command, seconds, name in self.checks():
            for attempt in range(3):
                # A test that depends on timing can fail on a busy machine. Count a failure only
                # if it repeats and the unchanged copy passes the same check twice straight after.
                # A check that ran out of time gets a third run with three times the limit, and
                # is named with "(hung)" in the report if it runs out of that too.
                first = run(command, self.copy, seconds)
                if first == 0:
                    break
                again = run(command, self.copy, seconds)
                if again == 0:
                    break
                if first is None or again is None:
                    again = run(command, self.copy, 3 * seconds)
                    if again == 0:
                        break
                if all(run(command, self.base, seconds) == 0 for _ in range(2)):
                    return name + (" (hung)" if again is None else "")
                time.sleep(60)
            else:
                print(f"{name} fails on the unchanged sources too", flush=True)
                return UNMEASURED
        return None

    def run(self, file, text, fault):
        number, old, new, kind, column = fault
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
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file")
    parser.add_argument("--limit", type=int, default=0, help="try a random sample of this many faults")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--lines", default="", help="first-last,first-last... to limit the faults to parts of the file")
    parser.add_argument("--workers", type=int, default=1, help="for the first two stages; the third uses one")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--resume", action="store_true", help="keep the rows already in the report and skip their faults")
    parser.add_argument("--minutes", type=float, default=0, help="start no new fault after this long; exit 75 if some are left")
    parser.add_argument("--carry", metavar="REV", help="with --resume: the report was made at this revision; keep the rows of lines that did not change")
    parser.add_argument("--again", type=Path, help="retry only the survivors in this report")
    parser.add_argument("--sockets", action="store_true", help="second stage: the fast public tests and the fuzzer")
    parser.add_argument("--slow", action="store_true", help="third stage: the conformance gate and the deadline test")
    args = parser.parse_args()
    stage = 3 if args.slow else 2 if args.sockets else 1
    text = (ROOT / args.file).read_text()
    todo = faults(text)
    if args.again:
        with args.again.open(newline="") as rows:
            kept = {(int(row["line"]), int(row["column"]), row["fault"], row["source"])
                    for row in csv.DictReader(rows) if row["outcome"] == "SURVIVED"}
        todo = [fault for fault in todo if (fault[0], fault[4], fault[3], fault[1].strip()) in kept]
        assert len(todo) == len(kept), f"{len(kept) - len(todo)} survivors in {args.again} no longer match {args.file}"
    if args.lines:
        parts = [tuple(map(int, part.split("-"))) for part in args.lines.split(",")]
        todo = [fault for fault in todo if any(part[0] <= fault[0] <= part[-1] for part in parts)]
    if stage > 2:
        args.workers = 1
    if args.limit and args.limit < len(todo):
        todo = sorted(random.Random(args.seed).sample(todo, args.limit))
    moved = {}
    if args.carry:
        old = subprocess.run(["git", "show", f"{args.carry}:{args.file}"], cwd=ROOT, text=True, capture_output=True, check=True).stdout
        for a, b, size in difflib.SequenceMatcher(None, old.split("\n"), text.split("\n"), autojunk=False).get_matching_blocks():
            moved.update((str(a + i + 1), str(b + i + 1)) for i in range(size))
    rows = []
    if args.resume and args.report and args.report.exists():
        with args.report.open(newline="") as old:
            rows = [tuple(row.get(field) for field in FIELDS) for row in csv.DictReader(old) if row["outcome"] != UNMEASURED]
        if args.carry:
            rows = [(moved[row[0]], *row[1:]) for row in rows if row[0] in moved]
        # A row counts only while the source line still says the same.
        known = {(str(fault[0]), str(fault[4]), fault[3], fault[1].strip()): fault for fault in todo}
        rows = [row for row in rows if known.pop((row[0], row[1], row[2], row[4]), None)]
        todo = list(known.values())
    out = writer = None
    if args.report:
        out = args.report.open("w", newline="")
        writer = csv.writer(out)
        writer.writerow(FIELDS)
        writer.writerows(rows)
        out.flush()
    local, compared = threading.local(), threading.Lock()

    began = time.monotonic()

    def one(fault):
        if args.minutes and time.monotonic() - began > args.minutes * 60:
            return fault, None
        if not hasattr(local, "worker"):
            local.worker = Worker(stage)
            failed = local.worker.test()
            assert failed is None, f"the unchanged sources fail: {failed}"
            if stage == 2 and compared.acquire(blocking=False):
                assert run([*FUZZ, "--seed", "1", "--cases", "4000"], local.worker.base, 900) == 0, "the three servers disagree before any fault"
        return fault, local.worker.run(args.file, text, fault)

    left = 0
    with ThreadPoolExecutor(args.workers) as pool:
        for fault, outcome in pool.map(one, todo):
            if outcome is None:
                left += 1
                continue
            row = (fault[0], fault[4], fault[3], outcome, fault[1].strip())
            rows.append(row)
            if writer:
                writer.writerow(row)
                out.flush()
            if outcome == "SURVIVED":
                print(f"survived {args.file}:{fault[0]} {fault[3]}: {fault[1].strip()[:110]}", flush=True)
    valid = [row for row in rows if row[3] not in ("does not compile", UNMEASURED)]
    survived = [row for row in valid if row[3] == "SURVIVED"]
    unmeasured = sum(row[3] == UNMEASURED for row in rows)
    print(f"{args.file}: {len(rows)} faults, {len(rows) - len(valid) - unmeasured} did not compile, {unmeasured} not measured, "
          f"{len(valid) - len(survived)} caught, {len(survived)} survived")
    if left:
        print(f"{left} faults not tried yet. Run again with --resume.")
        sys.exit(75)


if __name__ == "__main__":
    main()
