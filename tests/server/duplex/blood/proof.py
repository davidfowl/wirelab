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


def check_calls(modules, symbol):
    # Verify a distinct SSA operand for each flag. The inverted result
    # must branch before sampling cancellation. The flag values and the
    # subsequent control flow through the final write remain assumptions.
    # The read and write closures share the name prefix but return values directly.
    callers = [body for text in modules.values() for body in re.findall(
        r"^define \w+ fastcc void @blood\$wire_wire\.run_duplex_[a-f0-9]+\$[a-f0-9]+\(.*?^}",
        text, re.M | re.S)]
    call = "call fastcc i1 @blood$wire_wire.duplex_end$" + symbol + "("
    pattern = (r"  (%r_\d+) = " + re.escape(call) +
               r"i1 (%r_\d+), i1 (%r_\d+), i1 (%r_\d+), i1 (%r_\d+)\)\n"
               r"  (%r_\d+) = xor i1 \1, true\n"
               r"  br i1 \6, label %bb_(\d+), label %bb_(\d+)\n")
    if not callers:
        raise ValueError("Missing Blood duplex producer")
    for body in callers:
        match = re.search(pattern, body)
        if (body.count(call) != 1 or not match or len(set(match.groups()[1:5])) != 4
                or match[7] == match[8] or not re.search(
                    rf"^bb_{match[8]}:\n  %r_\d+ = call fastcc i1 @blood\$std\.tasks\.scope_cancelled\$",
                    body, re.M)):
            raise ValueError("Unexpected Blood duplex terminal call")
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
