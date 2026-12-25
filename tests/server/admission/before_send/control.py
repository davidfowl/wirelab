"""Hold an ordinary reply unread while another client takes an idle slot."""
from contextlib import closing, ExitStack
import json
import time

from tests.interop import server
from tests.library import idle_slots as idle
from tests.server.admission.before_send.run import peek, progress


def control(port):
    with ExitStack() as stack:
        old = stack.enter_context(closing(idle.Client(port)))
        old.peer.sendall(idle.GET)
        time.sleep(.3)
        if peek(old.peer)["state"] != "data":
            raise AssertionError("expected unread reply")
        others = [stack.enter_context(closing(idle.Client(port))) for _ in range(progress.SLOTS - 1)]
        for peer in others:
            peer.get()
        time.sleep(.6)
        waiter = idle.admitted(port)
        if waiter >= idle.LIMIT:
            raise AssertionError(f"idle admission took {waiter} s")
        old.reply()
        received = time.monotonic_ns()
        time.sleep(idle.BUSY_PAUSE_MS / 1000)
        sample = peek(old.peer)
        send = time.monotonic_ns()
        old.peer.sendall(idle.GET)
        try:
            old.reply()
        except AssertionError as error:
            if error.args != (b"",) or sample["state"] != "eof":
                raise
            print(json.dumps(dict(waiter_s=waiter, received=received, sample=sample,
                                  send=send, eof=time.monotonic_ns())))
        else:
            raise AssertionError("expected EOF on oldest connection")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    with server([*progress.COMMAND, str(progress.PORT)], progress.PORT):
        control(progress.PORT)
