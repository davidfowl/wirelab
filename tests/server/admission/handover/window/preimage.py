"""Inputs to the archived Blood timing experiments before per-client refill."""
from functools import cache
from hashlib import sha256
from pathlib import Path
import subprocess

from ..clock import probe

ROOT = Path(__file__).resolve().parents[5]
REVISION = "3d50286b30693fa538d9823d6fce79b0faff237b"
ROOM = "src/blood/room.blood"
IDLE = "src/blood/idle.blood"
CHECKER = "evidence/check-idle-slots.py"
PINS = {
    ROOM: "155806d0a226e58bfaf8a4cb797259a54443274e1f40d4310eda55fe0164b246",
    IDLE: "3901c161efc69c3824e138d42238d82400d8fcfb7ac1d8f8f27f91e0acc279c5",
    CHECKER: "e10a1a2c528750b62a8dccf0b3777cafbdc1bc049393e5ca4e07219514e33d09",
}


@cache
def source(name):
    data = subprocess.check_output(["git", "show", f"{REVISION}:{name}"], cwd=ROOT)
    if sha256(data).hexdigest() != PINS[name]:
        raise ValueError(f"changed historical input {name}")
    return data.decode()


def archive(dest, *patterns):
    # Keep definitions and their callers from one revision. In particular
    # #356 changed collect_body together with its caller and the Upload type.
    data = subprocess.check_output(["git", "archive", REVISION, *patterns], cwd=ROOT)
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "-xC", dest], input=data, check=True)
    for name in (ROOM, IDLE):
        if (dest/name).read_text() != source(name):
            raise ValueError(f"wrong archive source {name}")


def prepare(dest):
    archive(dest, "src/blood/*.blood", "examples/blood/*.blood")
    (dest/"workspace.blood").write_text(f'Workspace {{ members: ["src/blood", "{probe.HELLO}"] }}\n')
