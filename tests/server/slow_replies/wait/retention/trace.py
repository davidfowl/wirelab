"""Build a disposable Blood store with reply ownership and charge diagnostics."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

from ..build import POLICIES, STORE, digest, edit, prepare


def observe(tree):
    wire = tree / "src/blood"
    # Only the diagnostic store grants output through its ordinary host.
    for file in ("listener.blood", "shutdown.blood", "application.blood"):
        source = wire / file
        for line in source.read_text().splitlines():
            if line.startswith(("pub fn listen", "pub fn RequestBodyBudget.listen", "priv fn run_room<",
                                "priv fn room_workers<", "priv fn serve_forever<", "priv fn abandon<",
                                "priv fn end_upload<", "priv fn visit_guest<", "pub fn ServerProtocol.serve_connection<",
                                "    flush: () -> bool) needs", "    flush: () -> bool, mut exchange: Exchange) needs")):
                edit(source, (line, line.replace("needs { ", "needs { std.sys.Stdio, ")))
    # Unsent survives every subsequent wait_to_send. Keep the initial worker
    # with the bytes, including across more than one requeue.
    edit(wire / "idle.blood",
         ("priv struct Unsent {", """priv struct Unsent {
    origin: u64 = 0,
    parks: u64 = 0,
    returns: u64 = 0,"""),
         # A failed deliver has already reserved the charge via may_wait.
         ("    rest.sent = sent", "    rest.parks += 1\n    rest.sent = sent"))
    edit(wire / "application.blood",
         ("priv fn serve_application<", r"""priv fn trace_charge(full: Acceptor) -> u64 {
    full.room.unsent.load(.SeqCst)
}

priv fn trace_done(full: Acceptor, slot: u64, ordinal: u64, parked: u64,
    origin: u64, parks: u64, returns: u64) needs { std.sys.Stdio } {
    let changed: u64 = if origin == std.perf.thread_id() { 0 } else { 1 }
    let charged = trace_charge(full)
    std.sys.Stdio.write_err_bytes("D $slot $ordinal $parked $changed $charged $parks $returns\n") ?? ()
}

priv fn serve_application<"""),
         # A fresh GET after draining samples the whole listener's charge
         # before it replies. Leave the store's normal 404 untouched.
         ("            let prepared = prepared_reply(chosen)", r"""            if listener is .Some(full) && std.bytes.eq(req.request.target.view_of(), b"/__charge") {
                let charged = trace_charge(full)
                std.sys.Stdio.write_err_bytes("Q $charged\n") ?? ()
            }
            let origin = std.perf.thread_id()
            let prepared = prepared_reply(chosen)"""),
         ("            if status == 0 && res.hints {", """            let large_get = res.body.len() == 6291456 && std.bytes.eq(req.request.method.view_of(), b"GET")
            if status == 0 && res.hints {"""),
         ("Unsent { first: move first, body: move body,",
          "Unsent { origin, first: move first, body: move body,"),
         # Count the actual take_back call. Carry this count into the new
         # parked state only if there is another wait.
         ("        let (waited, unsent) = take_waiting(mut visit)",
          "        let returns: u64 = 0\n        let (waited, unsent) = take_waiting(mut visit)"),
         ("            take_back(full, size)", "            take_back(full, size)\n            returns = rest.returns + 1"),
         ("""                if move unsent is .Some(more) { wait_to_send(mut visit, exchange.until, move more, sent) }
                keep_request""", """                if move unsent is .Some(more) {
                    more.returns = returns
                    wait_to_send(mut visit, exchange.until, move more, sent)
                }
                keep_request"""),
         # The pinned store emits a separate body for 6 MiB. A successful
         # parked send exits via continue, bypassing the initial-send hook.
         ("""            if rest.close { return }
            continue""", """            if rest.body.len() == 6291456 && std.bytes.eq(req.request.method.view_of(), b"GET") {
                trace_done(full, index, i, 1, rest.origin, rest.parks, returns)
            }
            if rest.close { return }
            continue"""),
         ("""                    finish_write(until, flush)?
                    settle(app, mut exchange, .Completed)""", """                    finish_write(until, flush)?
                    settle(app, mut exchange, .Completed)
                    if large_get && listener is .Some(full) { trace_done(full, index, i, 0, origin, 0, 0) }"""))


def build(output, name, *, short_return=False):
    with tempfile.TemporaryDirectory() as temp:
        tree = Path(temp) / "source"
        prepare(tree, name)
        observe(tree)
        if short_return:
            # Keep the handoff counts exact but retain one byte of charge
            # on every resumed large reply. A dropped reply has size zero.
            edit(tree / "src/blood/application.blood",
                 ("            take_back(full, size)",
                  """            let refund = if size > 0 && rest.body.len() == 6291456 { size - 1 } else { size }
            take_back(full, refund)"""))
        for command in (["check"], ["lint"], ["build", "-o", "store"]):
            subprocess.run(["blood", *command], cwd=tree / STORE, check=True)
        shutil.copy(tree / STORE / "store", output)
    print(digest(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("policy", choices=POLICIES)
    parser.add_argument("--short-return", action="store_true",
                        help="negative control, refund one byte too little per large reply resumption")
    args = parser.parse_args()
    build(args.output.resolve(), args.policy, short_return=args.short_return)
