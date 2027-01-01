"""Drop the primary immediately after SIGHUP. Recover with no acknowledgement."""
import asyncio
import os
import signal
from pathlib import Path

from bench.rollout.receipts.reload import standby
from bench.rollout.receipts.replay import positive, require
from bench.soak import paced, run
from . import paced_loss, pressure, takeover

MARKS = ("held", "reload", "lost", "first", "takeover", "fresh", "released", "exited", "stopped")


class EarlyLoss(paced_loss.PacedLoss):
    def primary(self, channel, start):
        require(channel.recv() == "reload", "missing reload command")
        self.route(1)
        os.kill(self.master.pid, signal.SIGHUP)
        os.kill(os.getpid(), signal.SIGKILL)

    async def reload(self, index, now, step):
        require(index == 0 and self.width == 2, "expected one two-worker replacement")
        pid = self.controller.pid
        # Check both controllers' pipe identities while the primary is still
        # blocked on recv. No reply from it is needed for the transition.
        writers = takeover.pipes(self.hosts)
        for host, inode in zip(self.hosts, writers, strict=True):
            require(Path(f"/proc/{pid}/fd/{host.stdin.fileno()}").readlink() == Path(f"pipe:[{inode}]"),
                    "primary did not inherit a writer")
        step.update(primary_pid=pid, writers=writers, reload=now())
        self.channel.send("reload")
        code = await standby.wait_for_exit(self.controller)
        step.update(lost=now(), controller_exit=code, retained=takeover.pipes(self.hosts))
        require(code == -signal.SIGKILL and all(host.poll() is None for host in self.hosts),
                "unexpected process exit")
        require(self.channel.poll(), "primary channel still open")
        try:
            self.channel.recv()
        except EOFError:
            step["channel_eof"] = True
        else:
            raise ValueError("unexpected primary acknowledgement")
        workers, events, gone = await standby.first_retirement(self.state, self.width)
        step.update(first=now(), first_worker=workers.index(next(iter(gone))),
                    at_first=dict(workers=workers, events=events))
        step["held_after_loss"] = int(await run.ask(self.origins[0], b"/free"))
        step["credit_queries"] += 1
        require(step["held_after_loss"] == run.BUDGET - 2, "upload no longer held")
        step["takeover"] = now()
        await asyncio.sleep(paced_loss.OBSERVE / paced.SECOND)
        step["observed"] = now()

    async def exercise(self, row, start):
        try:
            await super().exercise(row, start)
        finally:
            log = (self.root / "workers.log").read_text()
            row["step"]["reload_senders"] = standby.reload_senders(log, self.master.pid)


def check_control(row, template):
    step = row["step"]
    require(step.get("channel_eof") is True and "at_loss" not in step, "expected no acknowledgement")
    require(positive(step["primary_pid"]) and step["reload_senders"] == [step["primary_pid"]]
            and positive(step["reload_senders"][0]), "wrong or repeated reload sender")
    takeover.check_control(row, template, marks=MARKS, snapshot="at_first")


def validate(rows):
    return paced_loss.check_windows(rows, check_control, MARKS, "without acknowledgement")


def capture(archives, nginx, rows):
    pressure.exercise(archives, nginx, rows, EarlyLoss)
    return validate(rows)


if __name__ == "__main__":
    pressure.main(capture, validate, __doc__)
