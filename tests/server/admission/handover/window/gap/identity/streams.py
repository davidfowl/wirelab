"""Join one ten-client Blood wave to worker slots without retaining source ports."""
from tests.library.idle_slots import SLOTS

EVENTS = {"accept", "idle", "admit", "reply", "notice", "select", "probe", "rescued", "retire", "leave"}


def normalize(lines, ports):
    """The caller removes the readiness connection. Roles follow client order."""
    if (len(ports) != 10 or any(type(p) is not int or not 0 < p < 65536 for p in ports)
            or len(set(ports)) != 10):
        raise ValueError("expected ten distinct client ports")
    remaining = {port: role for role, port in enumerate(ports, 1)}
    active, last, events = {}, {}, []
    for line in lines:
        if isinstance(line, bytes):
            line = line.decode("ascii")
        stamp, slot, name, value = line.split()
        if name not in EVENTS or not all(x.isascii() and x.isdecimal() for x in (stamp, slot, value)):
            raise ValueError("invalid probe event")
        stamp, slot, value = int(stamp), int(slot), int(value)
        # Different workers can flush in either order. Keep the last stamp
        # across leave so a replacement cannot predate the old occupant.
        if not (slot < SLOTS["blood"] and 0 < stamp < 2**64 and value < 2**64):
            raise ValueError("invalid worker or clock")
        if stamp < last.get(slot, 0):
            raise ValueError("worker clock went backwards")
        last[slot] = stamp
        if name == "accept":
            if slot in active or value not in remaining:
                raise ValueError("ambiguous accept")
            active[slot] = value = remaining.pop(value)
        if slot not in active:
            raise ValueError("event outside worker lifetime")
        events.append([stamp, slot, active[slot], name, value])
        if name == "leave":
            if value != 0:
                raise ValueError("unexpected leave value")
            del active[slot]
    if remaining or active:
        raise ValueError("incomplete wave")
    return events
