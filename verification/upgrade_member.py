"""Recognize the .NET 11 span reader and export its comparison modes and token alphabet."""
from pathlib import Path

from verification.body import Body
from verification.upgrade_quota import block, inspect


def shape(data, parameters):
    # Preserve every local, immediate, branch destination and resolved symbol.
    # The inspector gets opcodes and instruction boundaries from System.Reflection.Emit.
    code = bytes.fromhex(data["bytes"])
    lines = [f"local {i} {name}" for i, name in enumerate(data.get("locals", []))]
    for row in data["rows"]:
        start, end = row["start"], row["end"]
        opcode = row["name"]
        if start in parameters:
            if opcode not in ("ldc.i4.4", "ldc.i4.5"):
                raise ValueError("Unknown StringComparison")
            opcode = parameters[start]
        if row["targets"]:
            operand = " -> " + ", ".join(map(str, row["targets"]))
        elif row["symbol"] is not None:
            symbol = row["symbol"]
            operand = " " + (repr(symbol) if opcode == "ldstr" else symbol)
        else:
            width = 2 if code[start] == 0xfe else 1
            raw = code[start + width:end]
            operand = " " + str(int.from_bytes(raw, "little")) if raw else ""
        lines.append(f"{start} {opcode}{operand}")
    return lines


def check_fields(data):
    # The quota decoder checks the exception region and counter accesses.
    # Match the entire remaining method, including paths that skip a call.
    if block(data)["entry"]:
        raise ValueError("Upgrade state reset")
    modes = {276: "versioned-name-comparison", 318: "bare-name-comparison"}
    expected = Path(__file__).with_name("upgrade_member.cil").read_text().splitlines()
    actual = shape(data, modes)
    if actual != expected:
        for got, want in zip(actual, expected):
            if got != want:
                raise ValueError(f"Unexpected Upgrade instruction {got!r}, expected {want!r}")
        raise ValueError("Unexpected Upgrade method length")
    # ECMA-335 ldc.i4.4 and ldc.i4.5. StringComparison.Ordinal is 4,
    # OrdinalIgnoreCase is 5. The version span always uses SequenceEqual.
    return {name: bytes.fromhex(data["bytes"])[pc] for pc, name in modes.items()}


def alphabet(data):
    rows = shape(data, {})
    chars = data["rows"][3]["symbol"]
    if not chars.isascii() or rows != [
        "0 ldarg.0", "1 call System.Char::Boolean IsAsciiLetterOrDigit(Char)",
        "6 brtrue.s -> 20", f"8 ldstr {chars!r}", "13 ldarg.0",
        "14 call System.String::Boolean Contains(Char)", "19 ret", "20 ldc.i4.1", "21 ret",
    ]:
        raise ValueError("Unexpected Token implementation")
    return list(chars.encode("ascii"))


def read(assembly):
    return check_fields(inspect("upgrade-fields", assembly)), alphabet(inspect("upgrade-token", assembly))


def export(work, original, direct, altered):
    modes, chars = read(original)
    if read(direct) != (modes, chars):
        raise ValueError("Direct and public Upgrade readers differ")
    changed, other = read(altered)
    if other != chars or block(inspect("upgrade-fields", original)) != block(inspect("upgrade-fields", altered)):
        raise ValueError("The comparison control changed tokens or counter instructions")
    if inspect("upgrade-table", original) != inspect("upgrade-table", altered):
        raise ValueError("The comparison control changed the lookup")
    print("Name modes before and after the change", modes, changed)
    print("ASCII punctuation", chars)
    with (work / "MemberBytes.lean").open("w") as out:
        print("namespace MemberBytes", file=out)
        print(f"def punctuation : List Nat := {chars}", file=out)
        for name, values in (("original", modes), ("changed", changed)):
            bare = values["bare-name-comparison"]
            versioned = values["versioned-name-comparison"]
            print(f"def {name} : Nat × Nat := ({bare}, {versioned})", file=out)
        print("end MemberBytes", file=out)


def check_connection(assembly):
    """Connection may change its own flags and quota, never the Upgrade pair."""
    data = inspect("upgrade-connection", assembly)
    rows = data["rows"]
    accesses = [(r["name"], r["symbol"]) for r in rows
                if (r["symbol"] or "").startswith("Wire+Negotiation::")]
    allowed = ["Int32 emptyOptions", "Boolean Te", "Boolean Nominated", "Boolean Closing"]
    if accesses != [(op, "Wire+Negotiation::" + field)
                    for field in allowed for op in ("ldfld", "stfld")]:
        raise ValueError("Unexpected Connection access to negotiation state")
    args = [(r["start"], r["name"]) for r in rows if "arg" in r["name"]]
    if bytes.fromhex(data["bytes"])[30:32] != bytes([0x0f, 1]):
        raise ValueError("Unexpected Connection argument")
    if args != [(0, "ldarg.1"), (30, "ldarga.s")] + [
            (p, "ldarg.0") for p in (120, 121, 201, 202, 231, 232, 261, 262)]:
        raise ValueError("Unexpected Connection receiver load")


def check_slot(assembly, client):
    """Check static receiver uses. This does not determine dynamic execution order."""
    body = Body(assembly, *(["switch"] if client else []))
    rows, slot, value = body.rows, "Wire+Negotiation negotiation", "System.String value"
    args = "" if client else "Http11.HeaderProjection, Boolean ByRef, "
    index = body.only(f"Wire::System.ValueTuple`2[System.String,System.String] Field({args}System.ReadOnlySpan`1[System.Byte])")
    pair = "System.ValueTuple`2[System.String,System.String]::System.String Item"
    body.match(index, f"""
        call
        dup
        ldfld {pair}1
        stloc
        ldfld {pair}2
        stloc {value}""")
    if body.writes(value) != [index + 5]:
        raise ValueError("Field value local overwritten or address taken")
    connection = "Wire+Negotiation::Void Connection(System.ReadOnlySpan`1[System.Char])"
    upgrade = "Wire+Negotiation::Void Upgrade(System.ReadOnlySpan`1[System.Char], System.String)"
    span = "System.MemoryExtensions::System.ReadOnlySpan`1[System.Char] AsSpan(System.String)"
    protocol = ["ldarg System.String protocol"] if client else [
        "ldloc ServerApplication app", "callvirt ServerApplication::System.String get_UpgradeProtocol()"]
    observed = []
    for i in (i for i, r in enumerate(rows) if r["slot"] == slot):
        # A copy or a store would give the two methods different state.
        # ldloc is only allowed when the next instruction reads one field of it.
        load = rows[i]["name"].split(".")[0]
        if load not in ("ldloca", "ldloc") or (load == "ldloc" and rows[i+1]["name"] != "ldfld"):
            raise ValueError("Negotiation was copied or replaced")
        lines = [f"{load} {slot}"]
        if rows[i+1]["slot"] is not None:
            # The same local supplies the field value to both methods.
            tail = [connection] if rows[i+3]["symbol"] == connection else [*protocol, upgrade]
            lines += [f"ldloc {value}", f"call {span}", *tail[:-1], f"call {tail[-1]}"]
        else:
            lines.append(rows[i+1]["name"])
        end = body.match(i, "\n".join(lines))[-1]
        observed.append((end["name"], end["symbol"]))
    init = ("initobj", "Wire+Negotiation")
    closing = ("ldfld", "Wire+Negotiation::Boolean Closing")
    nomination = ("ldfld", "Wire+Negotiation::Boolean Nominated")
    if client:
        expected = [init, ("call", connection), ("call", upgrade), closing,
                    ("call", "Wire+Negotiation::Boolean get_Selected()"), nomination]
    else:
        expected = [init, ("call", upgrade), ("call", connection), closing, nomination,
                    ("call", "Wire+Negotiation::Boolean get_Offered()"),
                    ("ldfld", "Wire+Negotiation::Boolean Te")]
    if observed != expected:
        raise ValueError("Unexpected negotiation slot access")
    print(assembly.name, "client" if client else "server", "shared receiver", slot)
