"""Inputs to the archived Blood timing experiments before per-client refill."""
from functools import cache
from hashlib import sha256
from pathlib import Path
import subprocess

from ..clock import probe

ROOT = Path(__file__).resolve().parents[5]
REVISION = "3d50286b30693fa538d9823d6fce79b0faff237b"
# These trace builders predate gather_strays. Its registration of a
# returning socket would otherwise be mistaken for another new accept.
PARKED = "7dc7722f9434e25f8c0b388cc876d54f4ae244e2"
ROOM = "src/blood/room.blood"
IDLE = "src/blood/idle.blood"
CHECKER = "evidence/check-idle-slots.py"
PINS = {
    ROOM: "155806d0a226e58bfaf8a4cb797259a54443274e1f40d4310eda55fe0164b246",
    IDLE: "3901c161efc69c3824e138d42238d82400d8fcfb7ac1d8f8f27f91e0acc279c5",
    CHECKER: "e10a1a2c528750b62a8dccf0b3777cafbdc1bc049393e5ca4e07219514e33d09",
}


def git(command, revision, *args):
    try:
        return subprocess.check_output(["git", command, revision, *args], cwd=ROOT)
    except subprocess.CalledProcessError as error:
        commit = revision.split(":")[0]
        raise RuntimeError(f"Need the archived input {revision}. For a shallow checkout "
                           f"run git fetch origin {commit}") from error


@cache
def source(name):
    data = git("show", f"{REVISION}:{name}")
    if sha256(data).hexdigest() != PINS[name]:
        raise ValueError(f"changed historical input {name}")
    return data.decode()


def archive(dest, *patterns, revision=REVISION):
    # Keep definitions and their callers from one revision. In particular
    # #356 changed collect_body together with its caller and the Upload type.
    data = git("archive", revision, *patterns)
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "-xC", dest], input=data, check=True)
    for name in (ROOM, IDLE):
        if revision == REVISION and (dest/name).read_text() != source(name):
            raise ValueError(f"wrong archive source {name}")


def prepare(dest, *, revision=REVISION):
    archive(dest, "src/blood/*.blood", "examples/blood/*.blood", revision=revision)
    (dest/"workspace.blood").write_text(f'Workspace {{ members: ["src/blood", "{probe.HELLO}"] }}\n')


def trace_output(dest, *, departures=False):
    """Carry Stdio through the watcher, and through workers recording departures."""
    change = probe.change
    extra = ("priv fn visit_guest<", "priv fn end_upload<", "priv fn abandon<") if departures else ()
    for file in ("listener", "shutdown"):
        path = dest / f"src/blood/{file}.blood"
        source = path.read_text()
        for line in source.splitlines():
            if line.startswith(("pub fn listen", "pub fn RequestBodyBudget.listen", "priv fn run_room<",
                                "priv fn room_workers<", "priv fn serve_forever<", "priv fn with_watch(", *extra)):
                source = change(source, line, change(line, "needs { ", "needs { std.sys.Stdio, "))
        path.write_text(source)
