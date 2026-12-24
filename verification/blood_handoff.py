"""Read Blood's pre-optimization CONNECT and Upgrade decision in the library probe."""
import os
import re
import shutil
import subprocess

from verification.blood_grant import TEMPLATES, compare, definitions, number


def decision(modules):
    symbol, copies = definitions(modules, "handoff_gate")
    constants = {
        "FIRST": number(copies[0], r"icmp uge i64 %r_6, (\d+)"),
        "LIMIT": number(copies[0], r"icmp ult i64 %r_9, (\d+)"),
        "SWITCH": number(copies[0], r"icmp eq i64 %r_17, (\d+)"),
        "SINGLE": number(copies[0], r"icmp eq i64 %r_21, (\d+)"),
    }
    for body in copies:
        compare("handoff_gate", body, constants)

    # Host, scripted Net and the virtual clock specialize the same parser.
    # Check the immediate loads and the result branch. Slot layout and
    # meanings are assumptions of this pinned compiler, not derived here.
    template = (TEMPLATES / "accept_switch_call.template").read_text().replace("$HASH", "$" + symbol)
    # Extra locals shift all slots together in each specialization.
    sites = [re.sub(r"%slot_(\d+)", lambda m: f"%slot_{int(m[1]) + offset}", template)
             for offset in (0, 2, 3)]
    call = "call fastcc i1 @blood$wire_wire.handoff_gate$" + symbol + "("
    parsers = [body for text in modules.values() for body in re.findall(
        r"^define [^\n]*@blood\$wire_wire\.accept_switch_[a-f0-9]+\$[^\n]*\n.*?^}", text, re.M | re.S)]
    if (len(parsers) != len(sites) or any(body.count(call) != 1 for body in parsers)
            or any(sum(body.count(site) for body in parsers) != 1 for site in sites)):
        raise ValueError("Unexpected Blood handoff call")
    return "".join(f"def HandoffNumbers.{key.lower()} : Nat := {value}\n"
                   for key, value in constants.items())


def compile_lean(work, module, *claims):
    result = subprocess.run(["lean", "-o", module + ".olean", module + ".lean"], cwd=work,
                            env=dict(os.environ, LEAN_PATH=str(work)), text=True, timeout=180,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode or "sorryAx" in result.stdout:
        raise RuntimeError(result.stdout)
    for claim in claims:
        if f"'{claim}' does not depend on any axioms" in result.stdout:
            continue
        match = re.search(rf"'{re.escape(claim)}' depends on axioms: \[(.*?)\]", result.stdout, re.S)
        if not match or set(match[1].split(", ")) - {"propext", "Classical.choice", "Quot.sound"}:
            raise RuntimeError(result.stdout)
    print(result.stdout, end="")


def copy_probe(root, work):
    for directory in ("src/blood", "tests/library/blood"):
        (work / directory).mkdir(parents=True)
        for src in (root / directory).glob("[!.]*.blood"):
            shutil.copy(src, work / directory)
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
