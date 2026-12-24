"""Read Blood's pre-optimization CONNECT and Upgrade decision in the client probe."""
import re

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

    # The real and scripted Net layers specialize the same parser twice.
    # Check the immediate loads and the result branch. Slot layout and
    # meanings are assumptions of this pinned compiler, not derived here.
    template = (TEMPLATES / "accept_switch_call.template").read_text().replace("$HASH", "$" + symbol)
    sites = [template.replace("STATUS", status).replace("HEAD", head)
             for status, head in (("7", "9"), ("9", "11"))]
    call = "call fastcc i1 @blood$wire_wire.handoff_gate$" + symbol + "("
    parsers = [body for text in modules.values() for body in re.findall(
        r"^define [^\n]*@blood\$wire_wire\.accept_switch_[a-f0-9]+\$[^\n]*\n.*?^}", text, re.M | re.S)]
    if (len(parsers) != 2 or any(body.count(call) != 1 for body in parsers)
            or any(sum(body.count(site) for body in parsers) != 1 for site in sites)):
        raise ValueError("Unexpected Blood handoff call")
    return "".join(f"def HandoffNumbers.{key.lower()} : Nat := {value}\n"
                   for key, value in constants.items())
