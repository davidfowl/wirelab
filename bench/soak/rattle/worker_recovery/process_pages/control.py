"""Build the launcher, then omit the policy change in two controlled variants."""
from pathlib import Path
import subprocess
import tempfile

from ..report import require
from .capture import enabled, MODES

SOURCE = Path(__file__).with_name("launch.c")


def compile_launcher(root, source):
    code, exe = root / "launch.c", root / "launch"
    code.write_text(source)
    subprocess.run(["cc", "-std=c17", "-O2", "-Wall", "-Wextra", "-Werror", code, "-o", exe], check=True)
    return exe


def observe(exe, mode, status):
    # grep observes its own process after the same execv boundary as a listener.
    result = subprocess.run([exe, mode, "/bin/grep", "^THP_enabled:", "/proc/self/status"],
                            capture_output=True, text=True, timeout=10)
    require(result.returncode == status and enabled("self") == 1, "launch or parent policy")
    if status:
        require(not result.stdout, "executed despite error")
        return None
    return int(result.stdout.split()[1])


def check(folder):
    src = SOURCE.read_text()
    exe = compile_launcher(folder, src)
    require([observe(exe, m, 0) for m in MODES] == [1, 0], "listener policy")
    observe(exe, "unknown", 2)
    print("post-exec THP_enabled 1 then 0, parent stayed eligible, unknown policy rejected")
    skipped = src.replace("disable && prctl(", "disable && 0 && prctl(")
    require(skipped != src, "missing set")
    observe(compile_launcher(folder, skipped), "disable", 5)
    print("missing policy change blocked by final launcher check")
    unchecked = skipped.replace("!= disable)", "!= 0)")
    require(unchecked != skipped, "missing readback")
    # The command now succeeds. Its post-exec policy still reveals the omission.
    require(observe(compile_launcher(folder, unchecked), "disable", 0) == 1, "missing mutation")
    print("omission plus altered readback exits 0 with THP_enabled 1")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
