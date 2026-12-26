"""Inspect the option at both async call sites and the block before the Upgrade selector."""
from verification.body import Body, write
from verification.switch_path import CONNECT, selector
from verification.upgrade_member import check_slot

TUNNEL, FRAMING = "System.Boolean tunnel", "System.Boolean framing"
ALLOW = "System.Boolean allowConnectClose"
CLOSING = "Wire+Negotiation::Boolean Closing"
ERROR = "System.IO.InvalidDataException::Void .ctor(System.String)"
OPTIONS = "Http11.ClientOptions options"


def option_path(assembly):
    entry = Body(assembly, "HandoffAsync")
    call = "Wire::System.Threading.Tasks.Task`1[Http11.ClientHandoff] SwitchAsync(System.String, Http11.ClientOptions)"
    entry.match(entry.only(call) - 4, f"""
        ldloc Wire wire
        ldarg System.String protocol
        ldarg this
        ldfld Http11.ClientConnection::{OPTIONS}
        callvirt {call}""")
    caller = Body(assembly, "SwitchAsync")
    call = "Wire::System.Threading.Tasks.Task AcceptSwitch(Boolean, System.String, Int32, Boolean)"
    caller.match(caller.only(call) - 9, f"""
        ldarg this
        ldarg System.String protocol
        ldnull
        ceq
        ldarg System.String protocol
        ldarg {OPTIONS}
        callvirt Http11.ClientOptions::Int32 get_MaxInterim()
        ldarg {OPTIONS}
        callvirt Http11.ClientOptions::Boolean get_AllowConnectClose()
        call {call}""")
    for body, variable in ((entry, "System.String protocol"), (caller, "System.String protocol"), (caller, OPTIONS)):
        if body.writes(variable):
            raise ValueError("Unexpected update of " + variable)


def extract(assembly, path):
    option_path(assembly)
    check_slot(assembly, True)
    body = Body(assembly, "switch")
    upgrade = selector(body)
    # The close and framing tests run straight into the reflected 101 test.
    # Export the whole block. Lean decides whether its bytes keep the rule.
    last = body.by_pc[upgrade[0]["start"]]
    first = max(i for i in range(last) if body.rows[i]["slot"] == CONNECT)
    start, end = body.rows[first]["start"], upgrade[0]["start"]
    if (len(body.writes(TUNNEL)) != 1 or not first < body.writes(TUNNEL)[0] < last or body.writes(ALLOW)):
        raise ValueError("Unexpected update of the tunnel decision")
    # Nothing outside may skip the close block to reach the selector.
    body.closed(start, upgrade[-1]["end"])

    def operand(symbol, count=1):
        found = [body.token(i, symbol) for i in range(first, last) if body.rows[i]["symbol"] == symbol]
        if len(found) != count or any(token != found[0] for token in found):
            raise ValueError("Unexpected token for " + symbol)
        return found[0]

    values = dict(code=body.code(start, end), closing=operand(CLOSING),
                  allow=body.slot(ALLOW), tunnel=body.slot(TUNNEL), framed=body.slot(FRAMING),
                  closeError=operand("Connection closing"), frameError=operand("Unexpected framing on switch"),
                  ctor=operand(ERROR, 2))
    write(path, "ConnectCloseBytes", values)
    print("Checked both options loads. AcceptSwitch block", start, "to", end)
