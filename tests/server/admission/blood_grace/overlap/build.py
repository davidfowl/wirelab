"""Hold selected Blood workers before their final read in disposable builds."""
from pathlib import Path
import subprocess

from .. import build as parent
from ...blood_timing.probe import change

SELECT = 'sample(std.sys.Clock.now(), index, "selected", stamp)'
# idle_wait has Clock and Poll but no Tasks service. Wait on a separate
# poller so a peer arrival cannot wake this hold or consume a readiness event.
# Recheck the monotonic time if the wait returns early.
HOLD = """
            let began = std.sys.Clock.now()
            let timer = std.sys.Poll.open()?
            defer { let _ = try std.sys.Poll.close(mut timer) }
            let ticks: Vec<std.sys.PollEvent> = []
            loop {
                let elapsed = std.sys.Clock.now() - began
                if elapsed >= 500000000 { break }
                let _ = std.sys.Poll.wait(mut timer, mut ticks, .Some(500000000 - elapsed))?
            }"""

RANKED = "if since == GIVEN_UP || (since / 2 < mine / 2 && (since % 2 == 0 || now - since / 2 >= 300000000)) { longer += 1 }"
# As in ranked, BUSY is excluded and GIVEN_UP consumes a place. Since
# this worker is eligible, an earlier due time is necessarily eligible too.
DUE = """if since == GIVEN_UP { longer += 1 }
            else {
                let floor = if since % 2 == 1 { 300000000 } else { CROWD_INTERVAL_NS }
                let due = since / 2 + floor
                let my_due = mine / 2 + age
                if due < my_due || (due == my_due && i < index) { longer += 1 }
            }"""


def build(work: Path, arm: str) -> Path:
    app = parent.build(work, "ranked" if arm == "due" else arm)
    path = work / "src/blood/idle.blood"
    text = change(path.read_text(), SELECT, SELECT + HOLD)
    if arm == "due":
        text = change(text, RANKED, DUE)
    path.write_text(text)
    subprocess.run(["blood", "build", "-o", "overlap"], cwd=app.parent, check=True, timeout=300)
    return app.with_name("overlap")
