# Which read can wait on a retry?

The [observed runs](model.md) sample a receive after one readiness
report. The [compiled check](verify.py) follows the branch that chooses
the next read, including a second or later retry on the same path.

## Original retry

The check starts with the idle slot local in `Wire.Fill`. It requires
the slot's `Wait` to supply the cancellation token and the transport to
pass the `WatchedStream` guard before entering this loop.

| IL byte offset | Checked operation |
| --- | --- |
| 110 | Call `ReadAsync` with empty memory and the selected token. |
| 124 | Check completion. If pending, release the buffers before awaiting the same operation. |
| 147 | Pass the read window, the same token and the address of `end` to `ReadReady`. |
| 171 | On false, return to 110. The slot and token are unchanged. |
| 173 | On true, skip the ordinary stream path and reach the protected region's exit at 306. |

There is one await in the loop, on the empty read. The positive window
goes to a Boolean helper. The check matches the 43 instructions from
token selection through both exits, including all seven branch targets.
It rejects any other branch entering the middle of the block. As a
negative control it redirects the decoded false edge to the ordinary
stream path at 178. The verifier rejected this change at 171.

## What changes when the stream is reloaded?

The [reload variant](reload/edit.py) fetches the transport from Wire
before the empty read and casts it to WatchedStream after the await.
Its 44-instruction block has the same seven branch decisions. False at
182 returns to 108. True goes through 184 to the exit at 317. The
negative control redirects the retry to 189. Selecting the other
variant rejects each DLL at IL 106. This assumes the connection keeps
the same transport. The instruction check alone cannot tell us how
many bytes the suspended frame occupies.

## What changes when both transports share a wait?

The [common variant](common/edit.py) has one empty read for both socket
types. The verifier checks 78 instructions and 12 branch targets, including
the ordinary read after the loop. Byte offsets below refer to this build.

| Path | Required behavior |
| --- | --- |
| Either idle socket | Reach the same empty read at 118. Release buffers on a pending wait, then await at 154. |
| Linux watch | Recheck the transport at 166 and call `ReadReady` at 197. On success, jump from 202 to 276. |
| WouldBlock | Branch from 204 to 92. Recheck the slot and transport without selecting a new token. |
| Portable socket | Branch from 175 to ordinary input at 206. With no client late buffer, issue the positive read at 236 and await it at 261. |

Three separate decoded changes failed. Redirecting 204 to 206 sent the
retry to the ordinary read path. Redirecting 108 to 206 skipped the
portable empty wait. Redirecting 175 to 276 skipped the portable data
read. These are changes to control flow inspected in memory. The DLLs
are unchanged.

## What does the helper do?

A temporary copy of the [inspector](../../../../../verification/inspect/)
selects the sealed reader's methods. The check follows the call through
the override of `SocketWatch.Side.Try`. It checks all 29 instructions of
`ReadReady` and 38 of `Try`, including the branches and cleanup.

1. Sample cancellation before consuming a report. Set the destination.
2. Call synchronous `Socket.Receive` once. On `WouldBlock` (10035), clear
   `more` and return false. Report other errors to the caller. A successful
   zero count returns true, leaving EOF for the usual check.
3. Clear the destination in a finally block on the way out of the attempt,
   including failures. This drops the reader's reference. The separate
   `ReleaseBuffers` call above returns the actual lease on a pending wait.

A shared negative control sends successful receives down the WouldBlock
path. The check rejected the altered branch at IL 41 in `Try`.

This is a structural check of the managed input to Native AOT. It trusts
the IL decoder, local names from the PDB, runtime async await semantics
and the semantics of the socket, cancellation and buffer primitives.
It assumes the socket is already nonblocking and this side has one reader.
It does not verify emitted native instructions, pool behavior, progress
under repeated notifications or races with cancellation.
The portable reader, active request reads and the separate idle retirement
recovery path can still wait with a positive destination.

## Replay

Keep the DLL and its PDB from the [build](build.sh) alongside the paced
capture. The command checks the candidate DLL's SHA-256 against the first
line of `trials.jsonl` in that directory. Each negative control changes
decoded rows in memory only. The measured candidate digest was
`965536e147999e573752db64a9d50f1d7ca6715a88a688ac0cc9367638a71eb2`.

```bash
source env.sh
python -B -m bench.deployment.footprint.idle.retry.verify "$work"
```

Use each variant’s own output directory for [reload](reload/) and
[common](common/). Selecting a different variant fails the check.

```bash
python -B -m bench.deployment.footprint.idle.retry.verify --reload "$reload_work"
python -B -m bench.deployment.footprint.idle.retry.verify --common "$common"
```
