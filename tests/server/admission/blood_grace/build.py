"""Build the logged eight-worker Blood example in disposable directories."""
from pathlib import Path
import shutil
import subprocess

from ..blood_timing import probe
from ..blood_timing.probe import change


def grace(lib: Path, ranked: bool):
    # Only a successful persistent response can reach the next iteration.
    # The iteration counter starts over on each connection, including slot reuse.
    app = lib / "application.blood"
    app.write_text(change(app.read_text(), "await_request(mut idle,", "await_request(i != 0, mut idle,"))

    # Publish the reply bit and the start as ONE atomic sample. These short
    # experiments assume 0 < monotonic ns < (2^64 - 1) / 2. BUSY and GIVEN_UP
    # stay distinct. Restore nanoseconds for comparisons and for the trace.
    path = lib / "idle.blood"
    text = change(path.read_text(), "await_request(mut idle:", "await_request(replied: bool, mut idle:")
    text = change(text, "times[index].store(now, .SeqCst)", """let flag: u64 = if replied { 1 } else { 0 }
    times[index].store(now * 2 + flag, .SeqCst)""")
    text = change(text, "let stamp = times[index].load(.SeqCst)",
                  "let stamp = times[index].load(.SeqCst) / 2")
    text = change(text, "if std.sys.Clock.now() - mine < CROWD_INTERVAL_NS || !is_full(listener)",
                  """let now = std.sys.Clock.now()
    let age = if mine % 2 == 1 { 300000000 } else { CROWD_INTERVAL_NS }
    if now - mine / 2 < age || !is_full(listener)""")
    # Waiting still determines the batch size. A strictly older wait has
    # already met the 100 ms floor if mine did. Only its grace can shield it.
    older = "since / 2 < mine / 2"
    if ranked:
        older += " && (since % 2 == 0 || now - since / 2 >= 300000000)"
    text = change(text, "if since < mine || since == GIVEN_UP",
                  f"if since == GIVEN_UP || ({older})")
    path.write_text(text)


def build(work: Path, arm: str) -> Path:
    if arm not in ("stock", "age", "ranked"):
        raise ValueError(arm)
    work = work.resolve()
    for tree in ("src/blood", probe.HELLO):
        dest = work / tree
        dest.mkdir(parents=True)
        for file in (probe.ROOT / tree).glob("[!.]*.blood"):
            shutil.copy(file, dest)
    (work / "workspace.blood").write_text(f'Workspace {{ members: ["src/blood", "{probe.HELLO}"] }}\n')
    lib = work / "src/blood"
    if "pub workers: u16 = 8," not in (lib / "listener.blood").read_text():
        raise ValueError("Expected eight workers")
    probe.instrument(lib, None)
    if arm != "stock":
        grace(lib, arm == "ranked")
    app = work / probe.HELLO
    path = app / "main.blood"
    path.write_text(change(path.read_text(), "wire.listen(options, App {})?", """provide { Posix, HostAddress } {
                let budget = wire.RequestBodyBudget.new(options.max_buffered_body_bytes)
                budget.listen_with_addresses(.None, options, App {})?
            }"""))
    subprocess.run(["blood", "build", "-o", "hello"], cwd=app, check=True, timeout=300)
    return app / "hello"
