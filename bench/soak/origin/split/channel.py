"""One JSON object per line on a private duplex stream."""
import json

# The largest message is 120,000 steady turns, each with two ns counts.
MAX_BYTES = 16 << 20


def send(stream, **fields):
    data = json.dumps(fields, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    if len(data) > MAX_BYTES:
        raise ValueError("oversized driver report")
    stream.write(data)
    stream.flush()


def read(stream):
    line = stream.readline(MAX_BYTES + 1)
    if len(line) > MAX_BYTES or not line.endswith(b"\n"):
        raise ValueError("truncated or oversized driver report")
    value = json.loads(line)
    if not isinstance(value, dict):
        raise ValueError("expected a driver message")
    return value
