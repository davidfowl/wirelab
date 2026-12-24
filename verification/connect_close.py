"""Inspect the option at both async call sites and the block before the Upgrade selector."""
import re

from verification.upgrade_member import check_slot
from verification.upgrade_quota import inspect


def arguments(data, method, ops, symbols):
    rows = data["rows"]
    end, = [i for i, row in enumerate(rows) if row["symbol"] == method]
    block = rows[end + 1 - len(ops.split()):end + 1]
    targets = set(data["roots"]) | {t for row in rows for t in row["targets"]}
    names = [r["symbol"] for r in block[:-1] if r["symbol"]]
    if ([r["name"] for r in block] != ops.split()
            or any(r["start"] in targets for r in block[1:])
            or len(names) != len(symbols)
            or any(not re.fullmatch(pattern, name) for pattern, name in zip(symbols, names))):
        raise ValueError("Unexpected arguments for " + method)
    return block


def option_path(assembly):
    entry = r"Http11\.ClientConnection\+<HandoffAsync>d__\d+::"
    arguments(inspect("HandoffAsync", assembly),
              "Wire::System.Threading.Tasks.Task`1[Http11.ClientHandoff] SwitchAsync(System.String, Http11.ClientOptions)",
              "ldarg.0 ldfld ldarg.0 ldfld ldloc.1 ldfld callvirt",
              [entry + r"Wire <wire>5__\d+", entry + r"System\.String protocol",
               r"Http11\.ClientConnection::Http11\.ClientOptions options"])
    caller = r"Wire\+<SwitchAsync>d__\d+::"
    protocol = caller + r"System\.String protocol"
    options = caller + r"Http11\.ClientOptions options"
    block = arguments(inspect("SwitchAsync", assembly),
                      "Wire::System.Threading.Tasks.Task AcceptSwitch(Boolean, System.String, Int32, Boolean)",
                      "ldloc.1 ldarg.0 ldfld ldnull ceq ldarg.0 ldfld ldarg.0 ldfld callvirt "
                      "ldarg.0 ldfld callvirt call",
                      [protocol, protocol, options, r"Http11\.ClientOptions::Int32 get_MaxInterim\(\)",
                       options, r"Http11\.ClientOptions::Boolean get_AllowConnectClose\(\)"])
    if block[2]["symbol"] != block[6]["symbol"] or block[8]["symbol"] != block[11]["symbol"]:
        raise ValueError("Inconsistent protocol or options loads")


def extract(assembly, path):
    option_path(assembly)
    check_slot(assembly, True)
    data = inspect("switch", assembly)
    rows = data["rows"]
    raw = bytes.fromhex(data["bytes"])
    # The reflected 101 block starts 24 bytes before the only Selected
    # call. SwitchIL checks its bytes, field tokens and success target.
    selected, = [r for r in rows if r["symbol"] == "Wire+Negotiation::Boolean get_Selected()"]
    end = selected["start"] - 24
    first, = [r["start"] - 1 for r in rows if r["start"] < end and
              re.fullmatch(r"Wire\+<AcceptSwitch>d__\d+::Boolean connect", r["symbol"] or "")]
    body = [r for r in rows if first <= r["start"] < end]
    if not body or first != body[0]["start"] or body[-1]["end"] != end:
        raise ValueError("Unexpected CONNECT block boundary")
    # No outside jump may enter the close block, skip over it to the
    # start of the selector, or reach its success epilogue independently.
    [success] = [r["targets"][0] for r in rows if r["start"] == end + 44 and r["name"] == "leave.s"]
    incoming = list(data["roots"]) + [target for r in rows if not first <= r["start"] < end + 46
                                      for target in r["targets"]]
    if any(first < target < end + 46 or success <= target < len(raw) - 1 for target in incoming):
        raise ValueError("Unexpected entry into switch block")

    def operand(name, count=1):
        parts = [raw[r["start"]+1:r["end"]] for r in body if re.fullmatch(name, r["symbol"] or "")]
        if len(parts) != count or len(set(parts)) != 1 or len(parts[0]) != 4:
            raise ValueError("Unexpected token for " + name)
        return parts[0]

    machine = r"Wire\+<AcceptSwitch>d__\d+::"
    values = dict(code=raw[first:end], closing=operand(r"Wire\+Negotiation::Boolean Closing"),
                  allow=operand(machine + "Boolean allowConnectClose"),
                  framed=operand(machine + r"Boolean <framing>5__\d+"),
                  closeError=operand("Connection closing"), frameError=operand("Unexpected framing on switch"),
                  ctor=operand(r"System\.IO\.InvalidDataException::Void \.ctor\(System\.String\)", 2))
    with path.open("w") as out:
        print("namespace ConnectCloseBytes", file=out)
        for key, value in values.items():
            print(f"def {key} : List Nat := {list(value)}", file=out)
        print("end ConnectCloseBytes", file=out)
    print("Checked both options loads. AcceptSwitch block", first, "to", end)
