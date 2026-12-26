"""Assemble a disposable Debian User Mode Linux root for the network repeat."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from . import capture

ROOT = Path(__file__).resolve().parents[7]
INIT = """#!/bin/sh
[ "$$" = 1 ] || exit 1
export PATH=/bin:/sbin:/usr/bin
/bin/busybox --install -s /bin
trap 'sync; poweroff -f' EXIT
set -e
mount -t proc proc /proc
grep -q 'User Mode Linux' /proc/cpuinfo
mount -t sysfs sysfs /sys
mount -t tmpfs tmpfs /tmp
/sbin/ip link set lo up
insmod /sch_netem.ko
cd /work
python3 -B -m tests.server.admission.handover.comparison.trace.network.capture
echo WIRELAB_COMPLETE
"""


def stage(root, packages, native):
    for folder in ("bin", "sbin", "proc", "sys", "dev", "tmp", "work", "etc", "usr/bin", "usr/lib"):
        (root / folder).mkdir(parents=True)
    shutil.copy(packages / "usr/bin/busybox", root / "bin")
    (root / "bin/sh").symlink_to("busybox")
    [module] = (packages / "usr/lib/uml/modules").glob("*/kernel/net/sched/sch_netem.ko")
    shutil.copy(module, root / "sch_netem.ko")
    # System Python only. Keep the guest free of virtual environments,
    # working tree history, other binaries and application configuration.
    stdlib = Path("/usr/lib/python3.13")
    shutil.copytree(stdlib, root / "usr/lib/python3.13",
                    ignore=shutil.ignore_patterns("__pycache__", "site-packages", "dist-packages"))
    programs = ("/usr/sbin/ip", "/usr/sbin/tc", "/usr/bin/python3")
    for tool in programs:
        shutil.copy(tool, root / ("usr/bin" if tool == programs[-1] else "sbin"))
    deps = subprocess.check_output(["ldd", *programs, *stdlib.glob("lib-dynload/*.so")], text=True)
    for name in set(deps.split()):
        if name.startswith("/") and not name.endswith(":"):
            dest = root / name.lstrip("/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(name, dest)
    # Importing capture above loads the same driver modules used in the guest.
    for mod in tuple(sys.modules.values()):
        name = getattr(mod, "__file__", None)
        if name and Path(name).is_relative_to(ROOT) and str(name).endswith(".py"):
            dest = root / "work" / Path(name).relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(name, dest)
    shutil.copy(native, root / "work/rattle")
    (root / "init").write_text(INIT)
    (root / "init").chmod(0o755)


def boot(packages, native, output):
    if sys.version_info[:2] != (3, 13) or sys.platform != "linux":
        raise RuntimeError("use Debian 13 /usr/bin/python3")
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory() as tmp:
        job = Path(tmp)
        root = job / "root"
        stage(root, packages, native)
        runtime = job / "uml"
        runtime.mkdir()
        # No external network devices. The root and kernel runtime are new
        # for each invocation. Keep raw boot logs local.
        cmd = [packages / "usr/bin/linux.uml", "mem=512M", "rootfstype=hostfs", f"rootflags={root}",
               "rw", "init=/init", "con=null", "con0=fd:0,fd:1", "ssl=null", f"uml_dir={runtime}",
               "panic=1", "wirelab_trace=1"]
        result = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=180)
        if result.returncode or b"WIRELAB_COMPLETE" not in result.stdout.splitlines():
            sys.stderr.buffer.write(result.stdout[-2500:])
            raise RuntimeError("guest did not finish")
        with output.open("xb") as dest, (root / "work/packets.jsonl.gz").open("rb") as data:
            shutil.copyfileobj(data, dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", type=Path, help="extracted user-mode-linux and busybox-static")
    parser.add_argument("native", type=Path, help="instrumented native Rattle hello")
    parser.add_argument("output", type=Path, help="new .jsonl.gz file")
    args = parser.parse_args()
    boot(args.packages.resolve(), args.native.resolve(), args.output)
