"""Send one reload for a checked WireLab nginx route. Never retry an uncertain switch."""
import argparse
import asyncio
from contextlib import ExitStack, suppress
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import NamedTemporaryFile

from bench.rollout.receipts.reload import standby
from bench.rollout.receipts.replay import require
from bench.soak.run import BUDGET, ask
from evidence.server_build import edge
from evidence.server_build.b9923a21.rollout.run import driver, RC9, RC10
from evidence.server_build.d51511ae.rollout.run import RC11, RC12


def route(listener, port):
    return driver.template().replace("EDGE_PORT", str(listener)).replace("ORIGIN_PORT", str(port))


def check_nginx(digest, *, rc12):
    pair = (RC11, RC12) if rc12 else (RC9, RC10)
    for revision in pair:
        pins = driver.BASE / revision[:8] / "interop/SHA256SUMS"
        require(f"{digest}  peers/nginx/objs/nginx" in pins.read_text().splitlines(), "wrong nginx")


def switch(root, master, listener, current, target, *, lose_reply=False, rc12=False):
    """Acknowledge signal delivery only. Retirement requires the master's notices."""
    ports = {listener, current, target}
    require(len(ports) == 3 and all(0 < p < 65536 for p in ports), "invalid route")
    root = root.resolve()
    config = root / "nginx.conf"
    nginx = Path(f"/proc/{master}/exe")
    with ExitStack() as stack:
        directory = os.open(root, os.O_DIRECTORY)
        stack.callback(os.close, directory)
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        master_fd = os.pidfd_open(master)
        stack.callback(os.close, master_fd)
        require((root / "nginx.pid").read_text().strip() == str(master), "wrong master")
        check_nginx(edge.fingerprint(nginx), rc12=rc12)
        require(config.read_text() == route(listener, current), "unexpected current route")
        with NamedTemporaryFile("w", dir=root, delete=False) as staged:
            stack.callback(Path(staged.name).unlink, missing_ok=True)
            staged.write(route(listener, target))
        command = [nginx, "-e", "stderr", "-p", str(root) + "/", "-c", staged.name, "-t", "-q"]
        if os.geteuid() == 0:
            command += ["-g", "user root;"]
        subprocess.run(command, check=True, timeout=5)
        os.replace(staged.name, config)
        signal.pidfd_send_signal(master_fd, signal.SIGHUP)
        if lose_reply:
            os.kill(os.getpid(), signal.SIGKILL)
        print("signalled", flush=True)


async def change(proxy, index, now, step, *, rc12=False):
    """Exercise one acknowledged switch and one loss. The caller holds the POST."""
    def senders():
        return standby.reload_senders((proxy.root / "workers.log").read_text(), proxy.master.pid)

    previous = await asyncio.to_thread(senders)
    require(index in (0, 1) and len(previous) == index and proxy.master.poll() is None,
            "unexpected reload history")
    current, target = proxy.origins[index:index+2]
    step["reload"] = now()
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-B", "-m", "scripts.origin.switch", proxy.root, str(proxy.master.pid),
        str(proxy.port), str(current), str(target), *(["--lose-reply"] if index else []),
        *(["--rc12"] if rc12 else []), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    step["helper_pid"] = child.pid
    try:
        output, _ = await child.communicate()
    finally:
        if child.returncode is None:
            with suppress(ProcessLookupError):
                child.kill()
            await child.wait()
    step.update(helper_exit=now(), helper_status=child.returncode, acknowledged=output == b"signalled\n")
    expected = (-signal.SIGKILL, b"") if index else (0, b"signalled\n")
    require((child.returncode, output) == expected, "unexpected reload helper outcome")
    workers, _, gone = await standby.first_retirement(proxy.state, proxy.width, index)
    worker, = gone
    step.update(first=now(), first_worker=workers.index(worker) % proxy.width)
    require(await asyncio.to_thread(senders) == [*previous, child.pid], "wrong or repeated reload sender")
    step["held_after_switch"] = int(await ask(current, b"/free"))
    step["credit_queries"] += 1
    require(step["held_after_switch"] == BUDGET - 2, "upload no longer held")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    for name in ("master", "listener", "current", "target"):
        parser.add_argument(name, type=int)
    parser.add_argument("--lose-reply", action="store_true", help="test only: die after signalling")
    parser.add_argument("--rc12", action="store_true")
    switch(**vars(parser.parse_args()))
