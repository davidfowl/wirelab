"""Compare the same listener builds before and after the reader blocks."""
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import platform
from threading import Event, get_native_id
from time import monotonic_ns
from types import SimpleNamespace
from unittest.mock import patch

from .. import capture as reader
from ..capture import ORDER, broadcasts, candidate, placement, registration

MODES = ("ordinary", "waiting")
MEASURE = placement.measure
RESPONSE = reader.response


def release(ready, stat, stream):
    # Python can release the GIL while polling. Require the thread to
    # sleep after it reaches recv, before allowing the listener to run.
    try:
        if not ready.wait(5):
            raise TimeoutError("reader did not enter receive")
        deadline = monotonic_ns() + 5_000_000_000
        while (before := monotonic_ns()) < deadline:
            state = stat.read_bytes().rsplit(b") ", 1)[1].split()[0]
            if state == b"S":
                # Linux x86-64 recv() uses recvfrom (45). Read only its
                # decimal number and space. An unrelated sleep is insufficient.
                with stat.with_name("syscall").open("rb", buffering=0) as status:
                    if status.read(3) == b"45 ":
                        return before, monotonic_ns(), 45
        raise TimeoutError("reader did not block")
    finally:
        # On failure unblock the receive, then propagate the exception.
        stream.write("armed\n")
        stream.flush()


class Gate:
    def __init__(self, pool, stream):
        self.stream = stream
        self.pool = pool
        self.ready = Event()
        self.future = None

    def write(self, value):
        if value == "armed\n" and self.future is None:
            stat = Path(f"/proc/self/task/{get_native_id()}/stat")
            self.future = self.pool.submit(release, self.ready, stat, self.stream)
        elif value == "done\n" and self.ready.is_set():
            self.stream.write(value)
        else:
            raise ValueError("unexpected reader gate transition")

    def flush(self):
        if self.ready.is_set():
            self.stream.flush()

    def response(self, peer):
        if self.ready.is_set():
            return RESPONSE(peer)

        def recv(size, flags):
            if (size, flags) != (placement.SIZE, placement.socket.MSG_WAITALL):
                raise ValueError("changed blocking read")
            self.entered = monotonic_ns()
            self.ready.set()
            return peer.recv(size, flags)

        self.reply = RESPONSE(SimpleNamespace(recv=recv))
        self.sleeping = self.future.result()
        return self.reply


def observe(child, arm, queued, phases, *, pool):
    if pool is None:
        return reader.observe(child, arm, queued, phases, thread=True)
    gate = Gate(pool, child.stdin)
    wrapped = SimpleNamespace(pid=child.pid, stdin=gate, stdout=child.stdout)
    with patch.object(reader, "response", gate.response):
        sample = reader.observe(wrapped, arm, queued, phases, thread=True)
    start = gate.reply - sample[placement.COLUMNS.index("reply")]
    before, after, number = gate.sleeping
    sample.wait = [gate.entered - start, before - start, after - start, number]
    return sample


def encode(row, *, mode, hashes, **options):
    data = dict(row, mode=mode, hashes=hashes, readerClock=[s.clock for s in row["samples"]])
    if mode == "waiting":
        data["wait"] = [s.wait for s in row["samples"]]
    return json.dumps(data, **options)


def measure(binary, run, arm, mask, phases):
    hashes = [sha256(path.read_bytes()).hexdigest() for path in (binary, binary.with_name("Http11.dll"))]
    for mode in MODES if run % 2 == 0 else MODES[::-1]:
        codec = SimpleNamespace(loads=json.loads, dumps=partial(encode, mode=mode, hashes=hashes))
        # The helper is created lazily after measure sets client affinity.
        with ThreadPoolExecutor(max_workers=1) as executor:
            pool = executor if mode == "waiting" else None
            with (patch.object(placement, "exchange", partial(observe, pool=pool)),
                  patch.object(placement, "json", codec)):
                MEASURE(binary, run, arm, mask, phases)


if __name__ == "__main__":
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("requires Linux x86-64 recvfrom")
    with (candidate(), patch.object(registration, "counters", broadcasts),
          patch.object(placement, "measure", measure)):
        placement.capture(ORDER, True, registration=True)
