"""Match a lost whole GET to its worker in a validated blood_busy trace."""
from tests.library.busy_timeline import MS, ordered
from tests.library.idle_slots import IDLE_MS
from ..blood_timing.replay import INPUT, events


def match(trace, index, number):
    if not trace["logged"] or trace["split"] or not 0 <= index < len(trace["clients"]):
        return None
    client = trace["clients"][index]
    failure = client.get("failure")
    if (not failure or failure["index"] != index or failure["number"] != number or
            number < 1 or len(client["replies"]) != number or len(client["sends"]) != number + 1):
        return None

    # events separates successive owners of the same worker and checks that
    # selected and retire carry this idle stamp. A positive last receive
    # starts another request and cannot witness an empty recheck.
    own = events(trace["events"]).get(client["port"], [])
    inputs = [e.ns for e in own if e.name in INPUT]
    if len(inputs) != number or [e.name for e in own[-4:]] != ["idle", "selected", "retire", "leave"]:
        return None
    idle, selected, retired, leave = (e.ns for e in own[-4:])
    ordered(client["sends"][number - 1], inputs[-1], client["replies"][number - 1])
    # The worker can become idle before the client verifies the reply.
    ordered(inputs[-1], idle, idle + IDLE_MS * MS, selected, retired, leave)
    return dict(idle=idle, selected=selected, retired=retired, leave=leave)
