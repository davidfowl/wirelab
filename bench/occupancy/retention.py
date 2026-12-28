"""Linux memory observations outside the scheduled GET and refill timers."""
from pathlib import Path
from time import monotonic_ns, sleep

from bench.recovery import sockets

QUIET_MS = 500


def owned(pid):
    result = set()
    for fd in Path(f"/proc/{pid}/fd").iterdir():
        try:
            target = str(fd.readlink())
        except FileNotFoundError:
            continue
        if target.startswith("socket:["):
            result.add(int(target[8:-1]))
    return result


def pending(pid, peers):
    """Join each paused client's exact IPv4 tuple to an owned server inode."""
    def endpoint(address):
        host, port = address
        if host != "127.0.0.1":
            raise ValueError("expected IPv4 loopback")
        return f"0100007F:{port:04X}"

    wanted = {(endpoint(s.getpeername()), endpoint(s.getsockname())) for s in peers}
    found = {}
    for line in Path(f"/proc/{pid}/net/tcp").read_text().splitlines()[1:]:
        row = line.split()
        pair = tuple(row[1:3])
        if pair in wanted and row[3] == "01":
            found[pair] = (int(row[9]), int(row[4].split(":")[0], 16))
    inodes = {inode for inode, _ in found.values()}
    if len(inodes) != len(peers) or not inodes <= owned(pid):
        raise RuntimeError("expected one owned server socket per paused peer")
    if any(size <= 0 for _, size in found.values()):
        raise RuntimeError("empty send queue on a paused socket")
    return found


class Retention:
    def __init__(self, pid, baseline):
        self.pid = pid
        self.baseline = baseline
        self.row = {}
        self.events = []
        self.start = monotonic_ns()
        self.sample("before")
        self.mark(f"before({sockets(pid) - baseline})")

    def mark(self, event):
        self.events.append(event)

    def sample(self, phase):
        # Read both counters from one rollup. Anonymous PSS is part of PSS.
        fields = {}
        for line in Path(f"/proc/{self.pid}/smaps_rollup").read_text().splitlines():
            key, _, value = line.partition(":")
            if key in ("Pss", "Pss_Anon"):
                fields[key] = int(value.split()[0])
        self.row[f"{phase}_pss_kib"] = fields["Pss"]
        self.row[f"{phase}_anon_kib"] = fields["Pss_Anon"]
        self.row[f"{phase}_ns"] = monotonic_ns() - self.start

    def opened(self, peers):
        self.first = pending(self.pid, peers)
        self.row["open_tx_bytes"] = sum(size for _, size in self.first.values())

    def blocked(self, peers):
        self.sample("blocked")
        last = pending(self.pid, peers)
        if {k: v[0] for k, v in last.items()} != {k: v[0] for k, v in self.first.items()}:
            raise RuntimeError("paused socket changed during measurement")
        self.row["blocked_tx_bytes"] = sum(size for _, size in last.values())
        self.mark(f"held({sockets(self.pid) - self.baseline},{len(last)})")

    def recovered(self):
        self.sample("refilled")
        original = {inode for inode, _ in self.first.values()}
        survivors = original & owned(self.pid)
        self.mark(f"recovered({sockets(self.pid) - self.baseline},{len(survivors)})")
        self.row["events"] = " ".join(self.events)
        sleep(QUIET_MS / 1000)
        self.sample("quiet")
        if survivors or sockets(self.pid) != self.baseline:
            raise RuntimeError("incomplete socket recovery")
        return self.row
