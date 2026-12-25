"""Recognize the complete append helpers, then export their separator bytes to Lean."""
import json
import re
import subprocess

from verification.blood_grant import compare, definitions
from verification.outbound import INSPECT, ROOT


def cil(assembly):
    def inspect(mode):
        return json.loads(subprocess.check_output(["dotnet", INSPECT, mode, assembly]))["rows"]

    helper = inspect("declaration")
    [literal] = [r["symbol"] for r in helper if r["name"] == "ldsflda"]
    buffer = "Wire+ResponseBuffer::"
    span = "System.ReadOnlySpan`1[System.Byte]"
    # Count and start delimit the current declaration within the shared response buffer.
    if [(r["start"], r["name"], r["targets"], r["symbol"]) for r in helper] != [
        (0, "ldarg.0", [], None), (1, "call", [], buffer + "Int32 get_Count()"),
        (6, "ldarg.1", [], None), (7, "ble.s", [26], None),
        (9, "ldarg.0", [], None), (10, "ldsflda", [], literal), (15, "ldc.i4.2", [], None),
        (16, "newobj", [], span + "::Void .ctor(Void*, Int32)"),
        (21, "call", [], buffer + "Void Append(" + span + ")"),
        (26, "ldarg.0", [], None), (27, "ldarg.2", [], None),
        (28, "call", [], buffer + "Void AsciiText(System.String)"), (33, "ret", [], None)
    ]:
        raise ValueError("Unrecognized CIL declaration helper")
    target = "Wire::Void AppendDeclaredName(ResponseBuffer ByRef, Int32, System.String)"
    if sum(r["name"] == "call" and r["symbol"] == target for r in inspect("declaration-caller")) != 1:
        raise ValueError("Missing unique call from SerializeTrailers")
    return list(bytes.fromhex(literal))


def blood(modules):
    symbol, bodies = definitions(modules, "append_declared_name")
    [key] = re.findall(r"@\.qstr_([0-9a-f]{64})", bodies[0][0])
    for body in bodies:
        compare("append_declared_name", body, {"LITERAL": key})
    _, callers = definitions(modules, "prepare_trailers")
    for body in callers:
        if body[0].count("call fastcc i8 @blood$wire_wire.append_declared_name$" + symbol + "(") != 1:
            raise ValueError("Missing unique call from prepare_trailers")
    pattern = (r"^@\.qstr_" + key +
               r' = private unnamed_addr constant \[3 x i8\] c"([ -~]{2})\\00", align 1$')
    literals = set()
    for text in modules.values():
        if "@.qstr_" + key in text:
            [literal] = re.findall(pattern, text, re.M)
            literals.add(literal)
    [literal] = literals
    return list(literal.encode("ascii"))


def native():
    text = (ROOT / "src/rattle/declaration/src/lib.rt").read_text()
    signature = text[text.index("#[total]"):text.index("\n{\n")]
    pattern = (r"#\[total\]\npub fn append\(dst: &mut Vec<u8>, name: &\[u8\]\)\n"
               r"    ensures \{ length dst.old ≡ 0 → dst.new ≡ dst.old \+\+ name.now \}\n"
               r"    ensures \{ 0 < length dst.old → dst.new ≡ \(dst.old \+\+ "
               r"\[ (\d+), (\d+) \]\) \+\+ name.now \}")
    match = re.fullmatch(pattern, signature)
    if not match:
        raise ValueError("Unsupported Rattle append contract")
    return list(bytes(map(int, match.groups())))


def emit(path, spec, il, ir):
    path.write_text(f"""namespace DeclarationBytes
def spec (old name result : List UInt8) : Prop :=
  (old.length = 0 → result = old ++ name) ∧
  (0 < old.length → result = (old ++ {spec}) ++ name)
def cil : List UInt8 := {il}
def blood : List UInt8 := {ir}
end DeclarationBytes
""")
