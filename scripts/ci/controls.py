"""Run what verify.sh runs, without the native Rattle compiler.

    python3 -B -m scripts.ci.controls --part 1/4
    python3 -B -m scripts.ci.controls --rest --part 1/2
    python3 -B -m scripts.ci.controls --list

The list comes from verify.sh, so a check added there runs here too. By default these are the
scripts in evidence/, in any order. --rest is every other command, in the order of the file,
because some read what an earlier one wrote. Every check runs even after one fails. Rattle builds use rustc here and carry no native verdict. SKIPPED and
PIECES say what is left out, and every run prints it."""
import argparse
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
LINE = re.compile(r"\s*python3?(?: -[uB])* (evidence/[\w-]+\.py.*)")
BUILD = re.compile(r"\s*(dotnet build .*|rustc .*|\(cd [\w/-]+ && .*blood build.*\)|\(cd src/tls && cargo build.*\))")
LIMIT = 2700
# What verify.sh or the setup scripts leave ready, beyond the lines that BUILD finds.
FIRST = ("dotnet build comparison/kestrel -c Release", "dotnet build src/csharp -c Release",
         "(cd src/blood && blood build -o wire)", "(cd comparison/blood-http && blood pkg fetch)",
         "(cd vigil && mkdir -p bin && blood build -o bin/vigil)")
LAST = ("scripts/ci/rattle-rustc.sh",)
PROGRAMS = {"RATTLE_EXE": "src/rattle/bazel-bin/wire", "RATTLE_EXAMPLE": "src/rattle/bazel-bin/hello"}
# Lines of verify.sh that decide, name or announce something and check nothing.
STRUCTURE = re.compile(r"#.*|set .*|cd .*|source .*|case .*|\w+\)( .*)?|\*\) .*|;;|esac|if .*|else|fi|echo .*|exit .*|export .*|test -x .*|\}|")
# Why a check cannot run without the native compiler or another tool the job lacks.
NATIVE = "alters Rattle and builds it with the native compiler"
OUTPUT = "alters the output of the native Rattle build"
SKIPPED = {
    **dict.fromkeys(("evidence/check-native-grant.py", "evidence/check-request-weak.py", "evidence/check-rattle-body-rate.py",
                     "evidence/check-rattle-errors.py", "evidence/check-rattle-read.py", "evidence/check-rattle-upgrade.py",
                     "evidence/check-refill.py", "evidence/check-rattle-body-budget.py", "evidence/check-rattle-borrow.py"), NATIVE),
    "evidence/check-rattle-outcomes.py --build-control": OUTPUT,
    "evidence/check-rattle-plan.py": "reads the plan of the native Rattle build",
}
NATIVE_ONLY = "reads or makes the native Rattle build"
NEEDS_NATIVE = re.compile(r"bazel --|\.verdict |tools/rattle/")
VERDICT = "wants the verdict of the native Rattle compiler"
LEFT_OUT = {
    "src/c/preflight.sh": "needs CBMC and Frama-C",
    "src/c/prove.sh": "needs CBMC",
    "./evidence/check-antt.sh": "needs AnTT, which is built with the native Rattle compiler",
    "python -u -m tests.library.large_messages": "checks the native Rattle allocator",
    **dict.fromkeys((
        "python -u -m tests.server.upgrade.rattle.run src/rattle/bazel-bin/handler_checks",
        "python -u -m tests.library.rattle_startup",
        "bash tests/server/shutdown/vigil/races.sh rattle",
        "python -u -m tests.library.head_timeline",
        'python -B -m tests.library.session_control rattle standard --pair "$RATTLE_EXE" "$RATTLE_EXAMPLE"',
        "python -u -m bench.recovery --trials 1"), VERDICT),
}
# The languages these run for here. The Rattle half wants the native build.
NARROWED = {
    **{f"python -u -m tests.library.{name}": "csharp blood" for name in
       ("clients", "client_reuse", "client_close", "client_framing", "client_handshake", "pipelines", "startup", "separation")},
    "python -u -m tests.library.handoff": "'.NET 11' Blood",
    "python -B -u -m tests.server.shutdown.handover.plans": "'C#' Blood",
    "python -B tests/server/admission/connection_budget/check.py --controls": "--server csharp blood",
}
# The first command of each later part of --rest.
STARTS = ("src/rattle/tests",)
# What writes a file for a later part. It runs again, unreported, before that part.
WRITES = {
    "(cd lean && lean -o Chunks.olean Chunks.lean)", "bash evidence/check-chunk-stream.sh",
    "lean -c lean/Frame.c lean/Frame.lean", "leanc -O2 lean/Frame.c -o lean/frame",
    "lean --run lean/Policy.lean > ../scratch/lean-modes",
}
# What to run in place of a check that is too long for one job or partly native, and what that leaves out.
PIECES = {
    "evidence/check-address-limit.py": (["csharp", "blood"], "its Rattle control " + NATIVE),
    "evidence/check-listener-activation.py --rattle src/rattle/bazel-bin/activation --build-control":
        ([""], "its Rattle control " + NATIVE),
    "evidence/check-slow-requests.py": (["blood", "rattle"], None),
}
# Seconds, for the checks over a minute. Only the split between jobs uses them, so they may be rough.
SLOW = {
    "evidence/check-client-pool.py": 1400,
    "evidence/check-client-reuse.py": 944,
    "evidence/check-client-connect.py": 600,
    "evidence/check-slow-requests.py blood": 900,
    "evidence/check-slow-requests.py rattle": 900,
    "evidence/check-cve-public.py": 843,
    "evidence/check-targets.py": 667,
    "evidence/check-proxy-client.py": 300,
    "evidence/check-client-hosts.py": 400,
    "evidence/check-client-large.py": 300,
    "evidence/check-client-tls.py": 330,
    "evidence/check-fuzz-clients.py": 600,
    "evidence/check-upload-trailers.py": 538,
    "evidence/check-quiet-connections.py": 517,
    "evidence/check-interim.py": 515,
    "evidence/check-rattle-duplex.py": 513,
    "evidence/check-framing-edges.py": 451,
    "evidence/check-client-rules.py": 364,
    "evidence/check-csharp-watch.py": 357,
    "evidence/check-idle-slots.py": 345,
    "evidence/check-soak.py": 320,
    "evidence/check-fuzz.py": 290,
    "evidence/check-simulation.py": 276,
    "evidence/check-file-replies.py": 600,
    "evidence/check-client-interrupt.py": 190,
    "evidence/check-rattle-hints.py": 183,
    "evidence/check-outbound.py": 132,
    "evidence/check-long-replies.py": 118,
    "evidence/check-rollout.py": 108,
    "evidence/check-response-injection.py": 105,
    "evidence/check-blood-body-rate.py": 101,
    "evidence/check-request-deadline.py": 93,
    "evidence/check-head-paths.py": 85,
    "evidence/check-body-budget.py": 80,
    "evidence/check-client-boundary.py": 77,
    "evidence/check-error-writer.py": 75,
    "evidence/check-blood-server.py": 74,
    "evidence/check-blood-handoff.py": 73,
    "evidence/check-blood-body-budget.py": 68,
    "evidence/check-native-upgrade.py": 65,
    "evidence/check-pipeline.py": 60,
}


def commands(plan):
    """Each check in verify.sh, once, with the mode that uses rustc."""
    found = []
    for line in plan.splitlines():
        if match := LINE.fullmatch(line):
            words = shlex.split(match[1].replace('"${1:-native}"', "compat"))
            if words not in found:
                found.append(words)
    return found


def builds(plan):
    """The C# and Blood builds in verify.sh, which some checks expect to find."""
    return [*FIRST, *dict.fromkeys(match[1] for line in plan.splitlines() if (match := BUILD.fullmatch(line))), *LAST]


def whole(plan):
    """Its commands, with those that span lines joined."""
    found, command, joined = [], "", False
    for line in plan.splitlines():
        command += line.strip() if not command else line if joined else "\n" + line
        joined = command.endswith("\\")
        if command.endswith("\\"):
            command = command[:-1]
        elif command.startswith("#") or command.count("'") % 2 == 0 and not (command.startswith("for ") and line.strip() != "done"):
            found.append(command)
            command = ""
    return found


def others(plan):
    """Every command that is neither a build nor a script in evidence/, in order."""
    made = builds(plan)
    return [command.replace("${1:-native}", "compat") for command in whole(plan)
            if not (STRUCTURE.fullmatch(command) or LINE.fullmatch(command) or command in made)]


def reason(words):
    return SKIPPED.get(" ".join(words)) or SKIPPED.get(words[0])


def pieces(words):
    """The commands that stand for a check here."""
    if kept := PIECES.get(" ".join(words)):
        return [[words[0], *piece.split()] for piece in kept[0]]
    return [words]


def split(checks, parts):
    """Give each check to the part with the least work, longest first."""
    jobs = [[] for _ in range(parts)]
    load = [0] * parts
    for words in sorted(checks, key=lambda words: (-SLOW.get(" ".join(words), 10), words)):
        least = load.index(min(load))
        jobs[least].append(words)
        load[least] += SLOW.get(" ".join(words), 10)
    return jobs


def stretches(checks):
    """Cut the list at STARTS and keep its order."""
    cuts = [0, *(checks.index(start) for start in STARTS), len(checks)]
    return [checks[a:b] for a, b in zip(cuts, cuts[1:])]


def absent(command):
    """Why a command outside evidence/ is left out."""
    return NATIVE_ONLY if NEEDS_NATIVE.search(command) else LEFT_OUT.get(command)


def run(words, log):
    """Its exit status, or None when it outlasts the limit. Its children stop with it."""
    started = time.monotonic()
    with open(log, "wb") as output:
        command = ["bash", "-e", "-o", "pipefail", "-c", words] if isinstance(words, str) else [sys.executable, "-B", "-u", *words]
        child = subprocess.Popen(command, cwd=ROOT, env={**PROGRAMS, **os.environ}, stdin=subprocess.DEVNULL,
                                 stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            status = child.wait(LIMIT)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait()
            status = None
    return status, time.monotonic() - started


def shown(words):
    """One line for the reader, whichever kind of check it is."""
    return " ".join(words.split())[:180] if isinstance(words, str) else " ".join(words)


def report(lines):
    print("\n".join(lines), flush=True)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a") as summary:
            print("\n".join(lines), file=summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--part", default="1/1", help="which share to run, as 2/4")
    parser.add_argument("--rest", action="store_true", help="run the commands outside evidence/ instead")
    parser.add_argument("--build", action="store_true", help="first make the builds the checks expect")
    parser.add_argument("--list", action="store_true", help="show the shares and the skipped checks")
    parser.add_argument("--logs", type=Path, default=ROOT.parent / "scratch/controls")
    args = parser.parse_args()
    part, parts = map(int, args.part.split("/"))
    if not 1 <= part <= parts:
        parser.error("choose a part such as 2/4")
    plan = (ROOT / "verify.sh").read_text()
    if args.rest:
        checks = others(plan)
        jobs = stretches([command for command in checks if not absent(command)])
        if parts != len(jobs):
            parser.error(f"--rest has {len(jobs)} parts")
        ahead = [command for job in jobs[:part - 1] for command in job if command in WRITES]
        jobs = [[f"{command} {NARROWED[command]}" if command in NARROWED else command for command in job] for job in jobs]
        skipped = [f"- `{shown(command)}`: {why}" for command in checks
                   if (why := absent(command) or command in NARROWED and "its Rattle half " + VERDICT)]
    else:
        checks, ahead = commands(plan), []
        jobs = split([piece for words in checks if not reason(words) for piece in pieces(words)], parts)
        skipped = [f"- `{' '.join(words)}`: {why}" for words in checks
                   if (why := reason(words) or PIECES.get(" ".join(words), (None, None))[1])]
    if args.list:
        for number, job in enumerate(jobs, 1):
            print(f"part {number}:", *map(shown, job), sep="\n  ")
        print("skipped:", *skipped, sep="\n")
        return
    args.logs.mkdir(parents=True, exist_ok=True)
    if args.build:
        for command in [*builds(plan), *ahead]:
            print("preparing", command, flush=True)
            subprocess.run(["bash", "-e", "-c", command], cwd=ROOT, env={**PROGRAMS, **os.environ}, check=True, stdin=subprocess.DEVNULL, timeout=LIMIT)
    failed = []
    for words in jobs[part - 1]:
        name = shown(words)
        log = args.logs / (re.sub(r"[^\w.-]+", "_", name)[:200] + ".log")
        status, seconds = run(words, log)
        verdict = "passed" if status == 0 else f"over {LIMIT} s" if status is None else f"FAILED ({status})"
        print(f"{verdict} {seconds:.0f}s {name}", flush=True)
        if status != 0:
            failed.append(f"- `{name}`: {verdict}")
            if os.environ.get("GITHUB_ACTIONS"):
                print(f"::error title=Control {verdict}::{name}", flush=True)
            print("\n".join("    " + line for line in log.read_text(errors="replace").splitlines()[-25:]), flush=True)
    report([f"## {'Other commands' if args.rest else 'Controls'}, part {part} of {parts}", "",
            f"{len(jobs[part - 1]) - len(failed)} of {len(jobs[part - 1])} passed.", *failed])
    if part == 1:
        report(["", "Not run, and why:", "", *skipped])
    raise SystemExit(bool(failed))


if __name__ == "__main__":
    main()
