"""Check the pre-optimization Blood terminal decision against the duplex trace rule."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from tests.server.hints.ir import read_export
from verification.blood_grant import definitions
from verification.blood_handoff import compile_lean
from verification.blood_server import graph, render

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


# #436 saves the decision while clearing Exchange.partial for a completed
# response with an empty tail. Pin the emitted instructions through the
# cancellation and deadline branches. Input values, field layout,
# clock semantics and the final write remain assumptions.
TERMINAL = (HERE / "terminal.template").read_text().rstrip()


def shape(text):
    # Accept consistent temporary and label renumbering. Distinct names must
    # stay distinct, including the four flags and both pairs of successors.
    names = {}

    def rename(match):
        key = match[0]
        return names.setdefault(key, match[1] + str(len(names)))

    text = re.sub(r"Clock\.Live_[a-f0-9]+\$", "Clock.Live_INSTANCE$", text)
    text = re.sub(r"\$[a-f0-9]{32}\(", "$HASH(", text)
    return re.sub(r"\b(r_|bz8_|slot_|gep_f_|bb_)\d+\b", rename, text)


def check_branch(body, symbol):
    call = "call fastcc i1 @blood$wire_wire.duplex_end$" + symbol + "("
    start = re.search(r"^  %r_\d+ = " + re.escape(call), body, re.M)
    if not start or body.count(call) != 1 or body.count("@blood$std.tasks.scope_cancelled$") != 1:
        raise ValueError("Expected one Blood duplex terminal call and cancellation check")
    decision = "\n".join(body[start.start():].splitlines()[:len(TERMINAL.splitlines())])
    stop = start.start() + len(decision)
    if shape(decision) != shape(TERMINAL):
        raise ValueError("Unexpected Blood duplex terminal branch")

    # Only the allocation, one store and two loads may mention this byte.
    slot = re.search(r"ptr (%slot_\d+),", decision)[1]
    before = body[:start.start()]
    if (before.splitlines().count(f"  {slot} = alloca i8, align 1") != 1
            or len(re.findall(rf"{slot}\b", body)) != 4):
        raise ValueError("Unexpected use of the saved Blood duplex decision")
    # The two final labels have no definitions inside the template. Bind
    # the refusal edge to the block calling failure, not just to a new name.
    refusal, proceed = re.findall(r"label %(bb_\d+)", decision.splitlines()[-1])
    failure = re.match(rf"\n{refusal}:\n((?:  .+\n)+){proceed}:\n", body[stop:])
    if (not failure or failure[1].count("call fastcc i8 @blood$wire_wire.failure_") != 1
            or not failure[1].splitlines()[-1].startswith("  br ")
            or failure[1].count("  br ") != 1):
        raise ValueError("Unexpected Blood duplex refusal edge")

    # The adjacent cleanup block has a separate entry. No outside jump
    # may enter the tail test, decision reload or cancellation check.
    labels = set(re.findall(r"^(bb_\d+):", decision, re.M))
    targets = set(re.findall(r"label %(bb_\d+)", decision))
    outside = set(re.findall(r"label %(bb_\d+)", before + body[stop:]))
    if labels & targets & outside:
        raise ValueError("Unexpected entry into the Blood duplex terminal branch")


def check_calls(modules, symbol):
    # The read and write closures share the name prefix but return values directly.
    callers = [body for text in modules.values() for body in re.findall(
        r"^define \w+ fastcc void @blood\$wire_wire\.run_duplex_[a-f0-9]+\$[a-f0-9]+\(.*?^}",
        text, re.M | re.S)]
    if not callers:
        raise ValueError("Missing Blood duplex producer")
    for body in callers:
        check_branch(body, symbol)
    print("Checked the terminal branch in", len(callers), "duplex producer definition(s)")


def extract(modules):
    symbol, copies = definitions(modules, "duplex_end")
    blocks = graph(copies[0], "duplex_end")
    if any(graph(body, "duplex_end") != blocks for body in copies[1:]):
        raise ValueError("Inconsistent Blood duplex terminal decisions")
    check_calls(modules, symbol)
    first = re.fullmatch(r"\.branch 0 (\d+) (\d+)", blocks[0])
    if not first or first[1] == first[2]:
        raise ValueError("Expected the completion test first")
    changed = [f".branch 0 {first[1]} {first[1]}", *blocks[1:]]
    print("Decoded", len(blocks), "blocks in duplex_end")
    return "\n".join(["import BloodServerIR", "open BloodServerIR", "namespace BloodDuplexInputs",
                      render("gate", blocks), render("changed", changed), "end BloodDuplexInputs", ""])


def check(work, ir=None):
    if ir is None:
        ir = work / "ir"
        subprocess.run(["blood", "build", "--emit", "ir", "-o", ir], cwd=HERE, timeout=300, check=True)
    (work / "BloodDuplexInputs.lean").write_text(extract(read_export(ir, "duplex.main")))
    for module in ("DuplexResponse", "BloodServerIR", "BloodDuplex"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
    for module in ("DuplexResponse", "BloodServerIR", "BloodDuplexInputs"):
        compile_lean(work, module)
    claims = ("decoded", "linked", "terminal", "escapes", "premature")
    compile_lean(work, "BloodDuplex", *("BloodDuplex." + name for name in claims))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ir", type=Path, nargs="?", help="existing duplex test host IR export")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory), args.ir)
