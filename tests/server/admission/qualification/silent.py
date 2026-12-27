"""Run the silent-peer bounds and an intentionally early timer apart from busy clients."""
import json
from pathlib import Path
import tempfile

from tests.interop import server
from tests.library import busy_progress as busy, busy_timeline as timeline, idle_slots
from tests.server.admission import busy_probe


def run():
    if not __debug__ or (busy.SLOTS, idle_slots.IDLE_MS, idle_slots.LIMIT) != (128, 100, 1.0):
        raise RuntimeError("expected the original idle limits with assertions on")
    with server([*busy.COMMAND, str(busy.PORT)], busy.PORT):
        quiet = idle_slots.idle(busy.PORT, busy.SLOTS, False)
        silent = idle_slots.idle(busy.PORT, busy.SLOTS, True)
        waiter, eof = idle_slots.started(busy.PORT, busy.SLOTS, 1)
    print(json.dumps(dict(after_reply_ms=quiet * 1000, silent_ms=silent * 1000,
                         partial_ms=waiter * 1000, only_idle_eof_ms=eof)), flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        early = busy_probe.build(work, short_timer=True, handover=True)
        timeline.capture(early, work, "late")
        busy.check_timer(work)


if __name__ == "__main__":
    run()
