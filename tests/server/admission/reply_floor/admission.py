"""Run the existing C# admission checks once each on independent listeners."""
from tests.interop import server
from tests.library import idle_slots


def measure(command):
    if not __debug__:
        raise RuntimeError("run without -O")
    _, port = idle_slots.EXAMPLES["csharp"]
    slots = idle_slots.SLOTS["csharp"]
    cmd = [*command, str(port)]
    result = {"fresh_ms": None, "fresh_eof_ms": None, "silent_ms": None, "errors": []}

    try:
        with server(cmd, port):
            took, elapsed = idle_slots.started(port, slots, clock_tick_ms=1)
            result["fresh_ms"] = took * 1000
            result["fresh_eof_ms"] = elapsed
    except Exception as error:
        result["errors"].append(f"fresh: {error!r}")

    timing = {}
    try:
        with server(cmd, port):
            idle_slots.idle(port, slots, silent=True, trace=timing)
    except Exception as error:
        result["errors"].append(f"silent: {error!r}")
    # Preserve a verified late reply even if admission or a later check failed.
    if "received" in timing:
        result["silent_ms"] = (timing["received"] - timing["start"]) / 1_000_000
    return result
