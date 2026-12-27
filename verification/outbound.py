"""Extract .NET response decisions and match the corresponding Blood IR helpers."""
from collections import Counter
from pathlib import Path
import re
import subprocess

from verification.blood_grant import compare, definitions, number

ROOT = Path(__file__).resolve().parents[1]
INSPECT = ROOT / "verification/inspect/bin/Release/net11.0/Inspect.dll"


def translate(source, dest):
    term = r"(?:result|status|size|[0-9]+)"
    translate_clauses(source, dest,
                      "pub fn plan(status: usize, size: usize, head: bool) -> u8",
                      rf"head ≡ (?:true|false)|{term} (?:≡|≤|<) {term}",
                      "def outboundSpec (status size : Nat) (head : Bool) (result : Nat) : Prop :=")


def translate_trailers(source, dest):
    translate_clauses(source, dest,
                      "pub fn trailers(plan: u8, nominated: bool, willing: bool, supplied: bool) -> u8",
                      r"(?:supplied|nominated|willing) ≡ (?:true|false)|(?:plan|result|[0-9]+) (?:≡|<) (?:plan|[0-9]+)",
                      "def trailerSpec (plan : Nat) (nominated willing supplied : Bool) (result : Nat) : Prop :=")


def translate_capacity(source, dest):
    translate_clauses(source, dest,
                      "pub fn capacity(close: bool, length: bool) -> usize",
                      r"(?:close|length) ≡ (?:true|false)|result ≡ [0-9]+",
                      "def capacitySpec (close length : Bool) (result : Nat) : Prop :=")


def translate_field(source, dest):
    term = r"(?:name|value|result|[0-9]+|[0-9]+ - name)"
    translate_clauses(source, dest,
                      "pub fn field_fits(name: usize, value: usize) -> u8",
                      rf"{term} (?:≡|≤|<) {term}",
                      "def fieldSpec (name value result : Nat) : Prop :=")


def translate_clauses(source, dest, signature, pattern, declaration):
    """Translate the conjunction of all implications. Reject unknown syntax."""
    text = source.read_text()
    header = "#[total]\n" + signature + "\n"
    if text.count(header) != 1:
        raise ValueError(signature)
    clauses, brace, _ = text.split(header)[1].partition("\n{")
    if not brace or not clauses:
        raise ValueError("Missing contract or body")
    atom = re.compile(pattern)
    lines = [declaration]
    conditions = []
    for clause in clauses.splitlines():
        raw = re.fullmatch(r"    ensures \{ (.+) \}", clause)
        if not raw or not all(atom.fullmatch(a) for a in raw[1].split(" → ")):
            raise ValueError(clause)
        conditions.append("  (" + raw[1].replace("≡", "=") + ")")
    lines.append(" ∧\n".join(conditions))
    dest.write_text("\n".join(lines) + "\n")


def csharp(library, mode="outbound"):
    return bytes.fromhex(subprocess.check_output(["dotnet", INSPECT, mode, library], text=True))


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
    check_wrappers(modules)
    check_call(modules, "response_plan", symbol, "i8")
    return values


def trailers(modules):
    symbol, bodies = definitions(modules, "response_trailers")
    values = {"CONTENT": number(bodies[0], r"icmp eq i8 %r_1, (\d+)", 8)}
    for body in bodies:
        compare("response_trailers", body, values)
    check_call(modules, "response_trailers", symbol, "i1")
    return values


def capacity(modules):
    symbol, bodies = definitions(modules, "response_capacity")
    values = {
        "MAXIMUM": number(bodies[0], r"sub nuw i64 (\d+), \d+"),
        "DATE": number(bodies[0], r"sub nuw i64 \d+, (\d+)"),
        "CONNECTION": number(bodies[0], r"bb_2:\n  store i64 (\d+), ptr %slot_4"),
        "LENGTH": number(bodies[0], r"bb_6:\n  store i64 (\d+), ptr %slot_5"),
    }
    for body in bodies:
        compare("response_capacity", body, values)
    check_call(modules, "response_capacity", symbol, "i64")
    return values


def field(modules):
    symbol, bodies = definitions(modules, "response_field_fits")
    values = {
        "CEILING": number(bodies[0], r"sub nuw i64 (\d+), \d+"),
        "SEPARATOR": number(bodies[0], r"sub nuw i64 \d+, (\d+)"),
    }
    for body in bodies:
        compare("response_field_fits", body, values)
    # Both serializers use the same field loop. Check each edge separately.
    fields, loops = definitions(modules, "append_response_fields")
    call = f"call fastcc i1 @blood$wire_wire.response_field_fits${symbol}("
    if any(m[0].count(call) != 1 for m in loops):
        raise ValueError("Expected one field limit check in append_response_fields")
    for encoder in ("encode_with", "prepare_switch"):
        check_call(modules, "append_response_fields", fields, "i1", encoder)
    return values


def specializations(modules, encoder, expected):
    pattern = rf"^define [^\n]*@blood\$wire_wire\.({encoder}_[a-f0-9]+)\$"
    names = {fn for text in modules.values() for fn in re.findall(pattern, text, re.M)}
    if len(names) != expected:
        raise ValueError(f"Expected {expected} {encoder} specializations, found {len(names)}")
    for name in sorted(names):
        symbol, copies = definitions(modules, name)
        yield f"{name}${symbol}", copies


def check_wrappers(modules):
    # Shared replies (#297) moved the decisions into encode_with. Each of
    # the four clocks has two encode_response wrappers for that function.
    expected = Counter({name: 2 for name, _ in specializations(modules, "encode_with", 4)})
    targets = Counter()
    pattern = r"call fastcc i8 @blood\$wire_wire\.(encode_with_[a-f0-9]+\$[a-f0-9]+)\("
    for name, copies in specializations(modules, "encode_response", 8):
        calls = [re.findall(pattern, body[0]) for body in copies]
        if len(calls[0]) != 1 or any(call != calls[0] for call in calls):
            raise ValueError(f"Expected one consistent encode_with call in {name}")
        targets.update(calls[0])
    if targets != expected:
        raise ValueError("Expected two response wrappers per encode_with specialization")


def check_call(modules, name, symbol, result, encoder="encode_with"):
    # Live clock and the response-write, late-read and body-rate schedules.
    call = f"call fastcc {result} @blood$wire_wire.{name}${symbol}("
    for specialization, callers in specializations(modules, encoder, 4):
        if any(m[0].count(call) != 1 for m in callers):
            raise ValueError(f"Expected one {name} call in {specialization}")


def emit(path, code, values, namespace="OutboundBytes"):
    text = f"def {namespace}.cil : List Nat := {list(code)}\n"
    for name, value in values.items():
        text += f"def {namespace}.{name.lower()} : Nat := {value}\n"
    path.write_text(text)
