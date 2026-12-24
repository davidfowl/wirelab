"""Extract the native Upgrade transitions without assuming their answers."""
from pathlib import Path
import re

from verification.blood_grant import TEMPLATES, compare, definitions, number
from verification.outbound import translate_clauses

ROOT = Path(__file__).resolve().parents[1]


def clauses(work):
    source = ROOT / "src/rattle/upgrade/src/lib.rt"
    dest = work / "UpgradeClauses.lean"

    def translate_charge(src, name):
        translate_clauses(src, dest, "pub fn charge(used: usize) -> usize",
                          r"used < [0-9]+|[0-9]+ ≤ used|result ≡ (?:used \+ )?[0-9]+",
                          f"def {name} (used result : Nat) : Prop :=")
        return dest.read_text()

    exact = "    ensures { used < 16 → result ≡ used + 1 }\n"
    if source.read_text().count(exact) != 1:
        raise ValueError("Missing charge obligation")
    weak = work / "WeakUpgrade.rt"
    weak.write_text(source.read_text().replace(exact, ""))
    charge = translate_charge(source, "chargeSpec") + "\n" + translate_charge(weak, "weakChargeSpec")
    translate_clauses(source, dest, "pub fn step(state: usize, hit: bool) -> usize",
                      r"(?:state|result) ≡ [0-9]+|[0-9]+ ≤ state|hit ≡ (?:true|false)",
                      "def stepSpec (state : Nat) (hit : Bool) (result : Nat) : Prop :=")
    dest.write_text(charge + "\n" + dest.read_text())


ENTRY = """bb_0:
  store i64 0, ptr %slot_3, align 8
  br label %bb_1
"""
RESET = """bb_0:
  %gep_f_0 = getelementptr inbounds i8, ptr %arg_2, i64 480
  store i64 0, ptr %gep_f_0, align 8
  store i64 0, ptr %slot_3, align 8
  br label %bb_1
"""


def reader(body, step, match):
    text = body[0]
    # The only permitted extra receiver access is the deliberate reset at entry.
    # In this compiler build that adds two SSA register numbers and one GEP.
    reset = RESET in text
    if text.count(RESET if reset else ENTRY) != 1 or text.count("%arg_2") != 6 + int(reset):
        raise ValueError("Unexpected Blood Upgrade receiver access")
    cap = number(body, r"icmp ugt i64 %r_\d+, (\d+)")
    update = (TEMPLATES / "upgrade_charge.template").read_text().replace("LIMIT", str(cap))
    call = (TEMPLATES / "upgrade_call.template").read_text().replace("$STEP", "$" + step).replace("$MATCH", "$" + match)
    if reset:
        def shift(m):
            return m[1] + str(int(m[2]) + (2 if m[1] == "r_" else 1))
        def renumber(fragment):
            return re.sub(r"\b(r_|gep_f_|ovp_|ovb_|ov_trap_|ov_ok_|bz8_|cslp_|csll_)(\d+)", shift, fragment)
        update, call = renumber(update), renumber(call)
    update = update.replace("SITE", body[2] + ("_44" if reset else "_39"))
    if text.count(update) != 1 or text.count(call) != 1 or text.count("@blood$wire_wire.upgrade_step$") != 1:
        raise ValueError("Unexpected Blood Upgrade transition")
    for ptr in re.findall(r"(%gep_f_\d+) = getelementptr inbounds i8, ptr %arg_2,", text):
        if len(re.findall(re.escape(ptr) + r"\b", text)) != 2:
            raise ValueError("Unexpected alias of Blood Upgrade state")
    return reset, cap


def extract(modules, namespace):
    step, bodies = definitions(modules, "upgrade_step")
    cells = {f"CELL{i}": number(bodies[0], rf"store i64 (\d+), ptr %mtf_{i},") for i in range(8)}
    for body in bodies:
        compare("upgrade_step", body, {"SYMBOL": step, **cells})
    match, _ = definitions(modules, "selection_matches")
    _, readers = definitions(modules, "upgrade_line")
    [(reset, cap)] = {reader(body, step, match) for body in readers}
    print(namespace, "reset", reset, "limit", cap, "table", list(cells.values()))
    return (f"namespace {namespace}\ndef reset : Bool := {str(reset).lower()}\n"
            f"def limit : Nat := {cap}\ndef cells : List Nat := {list(cells.values())}\nend {namespace}\n")
