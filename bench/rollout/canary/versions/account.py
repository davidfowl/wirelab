"""Reconcile unordered nginx access rows with each peer's switch schedule."""
from ..trial import BODY, HOST


def account(rows, old_port, candidate_port, peers, count, *, trace=None, label="route"):
    """Count each reply once, including both crossing requests in the origin totals."""
    if any(type(n) is not int or n < 1 for n in (peers, count)):
        raise ValueError("expected positive peer and request counts")
    if old_port == candidate_port or any(type(p) is not int or not 1 <= p <= 65535
                                         for p in (old_port, candidate_port)):
        raise ValueError("expected distinct origin ports")
    origins = {f"{HOST}:{old_port}": "old", f"{HOST}:{candidate_port}": "candidate"}
    schedule = (["old"] * count + ["forward"] + ["candidate"] * count
                + ["rollback"] + ["old"] * count)
    pending = {f"{peer}-{seq}": (peer, seq) for peer in range(peers) for seq in range(len(schedule))}
    connections = {}
    # First stable request of each phase plus the two overlapping GETs.
    observed = (0, count, count + 1, 2 * count + 1, 2 * count + 2)
    targets = {}
    totals = dict(old=0, candidate=0)
    crossings = {switch: dict(old=0, candidate=0) for switch in ("forward", "rollback")}

    for row in rows:
        fields = row.split()
        if len(fields) != 7:
            raise ValueError("malformed access row or multiple upstream attempts")
        probe, connection, requests, address, upstream, status, size = fields
        if probe not in pending:
            raise ValueError("duplicate or unexpected probe")
        peer, seq = pending.pop(probe)
        if not connection.isascii() or not connection.isdecimal() or requests != str(seq + 1):
            raise ValueError(f"invalid downstream connection or request number for {probe}")
        number = int(connection)
        if connections.setdefault(peer, number) != number:
            raise ValueError(f"downstream reconnect for {probe}")
        if address not in origins or (upstream, status, size) != ("200", "200", str(len(BODY))):
            raise ValueError(f"expected one successful upstream attempt and reply for {probe}")

        origin = origins[address]
        if seq in observed:
            targets[peer, seq] = origin
        expected = schedule[seq]
        if expected in crossings:
            crossings[expected][origin] += 1
        elif origin != expected:
            raise ValueError(f"expected {expected} origin for {probe}, got {origin}")
        totals[origin] += 1

    if pending:
        raise ValueError(f"missing {len(pending)} probes")
    if len(set(connections.values())) != peers:
        raise ValueError("peers shared a downstream connection")
    if trace is not None:
        for peer in range(peers):
            print(f'trace "{label} peer {peer}"', file=trace)
            print("  from scenario 1 seed 0\n  observes sent\n  expect holds", file=trace)
            for step, seq in enumerate(observed):
                print(f'  sent({step + 1}, "{targets[peer, seq]}") {step}', file=trace)
            print(file=trace)
    return dict(clients_200=sum(totals.values()), downstream_connections=len(connections),
                **totals, **crossings)
