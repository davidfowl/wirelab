"""Observe an interrupted reload without issuing another SIGHUP."""
import asyncio
import re

from ..edge.account import TIMEOUT
from ..replay import require
from .outcome import retired
from .run import until


async def wait_for_exit(controller):
    """A pipe closing is not proof of death. Wait for the process sentinel."""
    loop = asyncio.get_running_loop()
    ready = asyncio.Event()
    loop.add_reader(controller.sentinel, ready.set)
    try:
        async with asyncio.timeout(TIMEOUT):
            await ready.wait()
        # The sentinel can close just before the kernel publishes exit status.
        await until(lambda: controller.exitcode is not None)
        return controller.exitcode
    finally:
        loop.remove_reader(controller.sentinel)


async def first_retirement(state, width, index=0):
    """Require the master to have started all replacements, with one old worker left."""
    snapshot = None

    def confirmed():
        nonlocal snapshot
        workers, events = state()
        gone = retired(workers, events, index, width)
        old = workers[index * width:(index + 1) * width]
        require(len(gone) < width, "lost the retiring worker with the pending request")
        if len(gone) == width - 1 and all(events[w] for w in old):
            snapshot = workers, events, gone
            return True
        return False

    await until(confirmed)
    return snapshot


def reload_senders(log, master):
    """Keep the master's SIGHUP observations, including any unexpected sender."""
    senders = []
    for line in log.splitlines():
        if f"[notice] {master}#" in line and "(SIGHUP) received" in line:
            match = re.search(r"signal 1 \(SIGHUP\) received from (\d+), reconfiguring$", line)
            require(match is not None, "unidentified nginx reload")
            senders.append(int(match[1]))
    return senders
