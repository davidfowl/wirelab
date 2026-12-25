"""Check the Blood upload and handoff decisions against the Lean boundary rule."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from tests.server.hints.ir import read_export
from verification.blood_grant import compare, definitions
from verification.blood_handoff import compile_lean
from verification.blood_server import graph, render

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def request_mask(modules):
    symbol, copies = definitions(modules, "request_close")
    mask, = re.findall(r"xor i1 %r_1, (true|false)", copies[0][0])
    for body in copies:
        compare("request_close", body, {"MASK": mask})
    handlers = [body for text in modules.values() for body in re.findall(
        r"^define \w+ fastcc void @blood\$wire_wire\.handle_input_[a-f0-9]+\$[a-f0-9]+\(.*?^}",
        text, re.M | re.S)]
    call = "call fastcc i1 @blood$wire_wire.request_close$" + symbol + "("
    if not handlers or any(body.count(call) != 1 for body in handlers):
        raise ValueError("Expected one close decision per emitted request handler")
    print("Checked request close calls in", len(handlers), "handlers")
    return mask


def check_prepare(modules, symbol):
    # Transport specializations differ by one temporary. Match the loads,
    # argument order and refusal edge. Field layout remains a trusted input.
    template = (HERE / "prepare_switch_call.template").read_text().replace("$HASH", "$" + symbol)
    sites = [template.replace("KIND", str(i)).replace("OFFER", str(i + 1))
             .replace("TUNNEL", str(i + 7)).replace("SELECTED", str(i + 8)) for i in (4, 5)]
    callers = [body for text in modules.values() for body in re.findall(
        r"^define \w+ fastcc noundef i1 @blood\$wire_wire\.prepare_switch_[a-f0-9]+\$[a-f0-9]+\(.*?^}",
        text, re.M | re.S)]
    call = "call fastcc i1 @blood$wire_wire.server_handoff_ready$" + symbol + "("
    if not callers or any(body.count(call) != 1 or not any(site in body for site in sites)
                          for body in callers):
        raise ValueError("Unexpected Blood handoff publication call")
    print("Checked final decision in", len(callers), "prepare_switch definitions")


def extract(modules):
    mask = request_mask(modules)
    symbol, helpers = definitions(modules, "server_handoff_ready")
    check_prepare(modules, symbol)
    ready = graph(helpers[0], "server_handoff_ready")
    if any(graph(body, "server_handoff_ready") != ready for body in helpers[1:]):
        raise ValueError("Inconsistent Blood publication decisions")
    # Negative control on the extracted graph. Both outcomes now take the
    # open path, so an unfinished request can reach an Upgrade callback.
    first = re.fullmatch(r"\.branch 0 (\d+) (\d+)", ready[0])
    if not first or first[1] == first[2]:
        raise ValueError("Expected initial branch on the close flag")
    changed = [f".branch 0 {first[2]} {first[2]}", *ready[1:]]
    print("Decoded", len(ready), "blocks in server_handoff_ready")
    return "\n".join(["import BloodServerIR", "open BloodServerIR", "namespace BloodUpgradeInputs",
                      f"def mask : Bool := {mask}", render("ready", ready), render("changed", changed),
                      "end BloodUpgradeInputs", ""])


def check(work, ir=None):
    if ir is None:
        ir = work / "ir"
        subprocess.run(["blood", "build", "--emit", "ir", "-o", ir], cwd=ROOT / "tests/library/blood",
                       timeout=300, check=True)
    (work / "BloodUpgradeInputs.lean").write_text(extract(read_export(ir, "checks.main")))
    for module in ("UpgradeRule", "RequestEnd", "BloodServerIR", "BloodUpgradeAfterBody"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
    for module in ("UpgradeRule", "RequestEnd", "BloodServerIR", "BloodUpgradeInputs"):
        compile_lean(work, module)
    claims = ("retirement", "linked", "suffix", "escapes", "missingEnd")
    compile_lean(work, "BloodUpgradeAfterBody", *("BloodUpgradeAfterBody." + name for name in claims))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ir", type=Path, nargs="?", help="existing tests/library/blood IR export")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory), args.ir)
