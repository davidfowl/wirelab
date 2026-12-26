"""Reconstruct a serial watcher's selections on one connection."""
from tests.library import busy_timeline as timeline


def pairs(rows, polls):
    if len({(e.slot, e.port) for e in rows}) > 1:
        raise ValueError("mixed connection identities")
    timeline.ordered(*(e.ns for e in rows))
    if any(a >= b for a, b in zip(polls, polls[1:])):
        raise ValueError("ambiguous poll order")

    decisions = ("candidate", "reject", "retire")
    markers = [e for e in rows if e.name in decisions]
    if len(markers) % 2:
        raise ValueError("unpaired selection marker")
    result = []
    for candidate, cas in zip(markers[::2], markers[1::2], strict=True):
        if candidate.name != "candidate" or cas.name not in ("reject", "retire"):
            raise ValueError("expected serial candidate and decision")
        # The worker can resume and start another wait before the watcher
        # logs its result. Slicing at candidate or CAS would hide that mark.
        view = [e for e in rows if e.name not in decisions or e is candidate or e is cas]
        mark, poll, _, _ = timeline.decision(view, polls)
        if not mark.ns < poll < candidate.ns < cas.ns:
            raise ValueError("ambiguous selection order")
        if any(candidate.ns < p <= cas.ns for p in polls):
            raise ValueError("poll during selection")
        if result:
            previous, _, _, outcome = result[-1]
            if outcome.ns >= poll or previous.value >= mark.value:
                raise ValueError("expected a later poll and a fresh idle stamp")
        result.append((mark, poll, candidate, cas))
    return result
