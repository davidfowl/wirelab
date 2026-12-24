"""Extract the entire .NET plan method and match Blood's unoptimized response helper."""
from pathlib import Path
import re
import subprocess

from verification.blood_grant import compare, definitions, number

ROOT = Path(__file__).resolve().parents[1]
INSPECT = ROOT / "verification/inspect/bin/Release/net11.0/Inspect.dll"


def translate(source, dest):
    """Accept only implications over the inputs and result of the total plan function."""
    text = source.read_text()
    header = "#[total]\npub fn plan(status: usize, size: usize, head: bool) -> u8\n"
    if text.count(header) != 1:
        raise ValueError("Expected one total plan function")
    clauses, brace, _ = text.split(header)[1].partition("\n{")
    if not brace or not clauses:
        raise ValueError("Missing plan contract or body")
    term = r"(?:result|status|size|[0-9]+)"
    atom = re.compile(rf"head ≡ (?:true|false)|{term} (?:≡|≤|<) {term}")
    lines = ["def outboundSpec (status size : Nat) (head : Bool) (result : Nat) : Prop :="]
    conditions = []
    for clause in clauses.splitlines():
        raw = re.fullmatch(r"    ensures \{ (.+) \}", clause)
        if not raw or not all(atom.fullmatch(a) for a in raw[1].split(" → ")):
            raise ValueError(clause)
        conditions.append("  (" + raw[1].replace("≡", "=") + ")")
    lines.append(" ∧\n".join(conditions))
    dest.write_text("\n".join(lines) + "\n")


def csharp(library):
    return bytes.fromhex(subprocess.check_output(["dotnet", INSPECT, "outbound", library], text=True))


def blood(modules):
    symbol, bodies = definitions(modules, "response_plan")
    # Match the longer placeholder before RESET.
    values = {
        "RESETPLAN": number(bodies[0], r"store i8 (\d+), ptr %slot_8, align 1\n  br label %bb_31\nbb_30:", 8),
        "HEADPLAN": number(bodies[0], r"store i8 (\d+), ptr %slot_10, align 1\n  br label %bb_36\nbb_35:", 8),
        "LOW": number(bodies[0], r"icmp ult i16 %r_1, (\d+)", 16),
        "HIGH": number(bodies[0], r"icmp ugt i16 %r_4, (\d+)", 16),
        "NOCONTENT": number(bodies[0], r"icmp eq i16 %r_13, (\d+)", 16),
        "UNCHANGED": number(bodies[0], r"icmp eq i16 %r_16, (\d+)", 16),
        "RESET": number(bodies[0], r"icmp eq i16 %r_30, (\d+)", 16),
    }
    for body in bodies:
        compare("response_plan", body, values)
    specializations = {name for text in modules.values() for name in
               re.findall(r"^define [^\n]*@blood\$wire_wire\.(encode_response_[a-f0-9]+)\$", text, re.M)}
    if len(specializations) != 1:
        raise ValueError("Expected one encode_response specialization")
    _, callers = definitions(modules, specializations.pop())
    call = "call fastcc i8 @blood$wire_wire.response_plan$" + symbol + "("
    if any(m[0].count(call) != 1 for m in callers):
        raise ValueError("Expected one response_plan call in encode_response")
    return values


def emit(path, code, values):
    text = f"def OutboundBytes.cil : List Nat := {list(code)}\n"
    for name, value in values.items():
        text += f"def OutboundBytes.{name.lower()} : Nat := {value}\n"
    path.write_text(text)
