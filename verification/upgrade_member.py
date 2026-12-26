"""Recognize the .NET 11 span reader and export its comparison modes and token alphabet."""
from pathlib import Path
import json
import subprocess

from verification.switch_path import INSPECT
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
    data = json.loads(subprocess.check_output(
        ["dotnet", INSPECT, *(["switch"] if client else []), assembly]))
    rows = data["rows"]
    slots = [i for i, r in enumerate(rows) if "::Negotiation " in (r["symbol"] or "")]
    if len({rows[i]["symbol"] for i in slots}) != 1:
        raise ValueError("Expected one shared negotiation slot")
    targets = set(data["roots"]) | {t for r in rows for t in r["targets"]}
    code = bytes.fromhex(data["bytes"])
    # The CONNECT decision can shift the local numbers. Follow the
    # actual Field tuple's Item2 store instead of assuming a slot.
    args = "" if client else "Http11.HeaderProjection, Boolean ByRef, "
    index, = [i for i, r in enumerate(rows) if r["symbol"] ==
              f"Wire::System.ValueTuple`2[System.String,System.String] Field({args}System.ReadOnlySpan`1[System.Byte])"]
    unpack = rows[index+1:index+6]
    if ([r["name"] for r in unpack] != ["dup", "ldfld", "stloc.s", "ldfld", "stloc.s"]
            or not unpack[1]["symbol"].endswith("::System.String Item1")
            or not unpack[3]["symbol"].endswith("::System.String Item2")
            or any(r["start"] in targets for r in unpack)):
        raise ValueError("Unexpected Field tuple unpack")
    value_local = code[unpack[4]["start"] + 1]
    if any(r is not unpack[4] and r["name"] in ("stloc.s", "ldloca.s")
           and code[r["start"] + 1] == value_local for r in rows):
        raise ValueError("Field value local overwritten or address taken")
    if not client:
        # Track the unique application field, independent of state-machine numbering.
        app_slot, = {row["symbol"].split("::", 1)[1] for row in rows
                     if row["name"] == "stfld" and "::ServerApplication <app>5__" in (row["symbol"] or "")}
    observed = []
    connection = "Wire+Negotiation::Void Connection(System.ReadOnlySpan`1[System.Char])"
    upgrade = "Wire+Negotiation::Void Upgrade(System.ReadOnlySpan`1[System.Char], System.String)"
    span = "System.MemoryExtensions::System.ReadOnlySpan`1[System.Char] AsSpan(System.String)"
    for i in slots:
        if rows[i-1]["name"] != "ldarg.0" or rows[i]["name"] != "ldflda":
            raise ValueError("Negotiation was copied or replaced")
        first = rows[i+1]
        if first["name"] == "ldloc.s":
            # The same local supplies the field value to both methods.
            if code[first["start"] + 1] != value_local:
                raise ValueError("Unexpected field value local")
            tail = [("call", span)]
            if rows[i+3]["symbol"] == connection:
                tail.append(("call", connection))
            elif client:
                tail.extend([("ldarg.0", None), ("ldfld", "System.String protocol"), ("call", upgrade)])
            else:
                tail.extend([("ldarg.0", None), ("ldfld", app_slot),
                             ("callvirt", "ServerApplication::System.String get_UpgradeProtocol()"),
                             ("call", upgrade)])
            for row, (op, symbol) in zip(rows[i+2:i+2+len(tail)], tail, strict=True):
                actual = row["symbol"]
                if op == "ldfld" and actual:
                    actual = actual.split("::", 1)[-1]
                if (row["name"], actual) != (op, symbol):
                    raise ValueError("Unexpected Upgrade or Connection call")
            end = i + 1 + len(tail)
        else:
            end = i + 1
        if any(r["start"] in targets for r in rows[i:end+1]):
            raise ValueError("Branch enters a negotiation access")
        observed.append((rows[end]["name"], rows[end]["symbol"]))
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
    print(assembly.name, "client" if client else "server", "shared receiver", rows[slots[0]]["symbol"])
