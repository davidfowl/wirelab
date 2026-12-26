# Was the second GET already on its way?

[Six-server comparison](../) · [Listener policy](../../../../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first) · [Open experiment #309](https://github.com/davidfowl/wirelab/issues/309)

**All 50 clients got at least one reply. Five attempts to reuse a
connection still got no bytes.** In each case native Rattle chose to
retire that socket before the client started writing. Four decisions
preceded even the client's decision to reuse. The fifth happened
while the client was late. All five local writes drained.

Here is that fifth attempt, in milliseconds from the start of round
two with nine clients. Peer 40 had already completed an exchange.

```text
Client     1559.75        1569.95                      1675.32   1675.86   1693.79
           choose reuse   write due                    write     drain     empty
Listener                              1653.30
                                      retire peer 40
```

An earlier send might have changed the outcome. This trace cannot
say what would have happened. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
permits idle closure. Giving an existing client more time also makes
a newcomer wait longer when every slot is occupied.

## Where did the wait end?

One native process per row, eight slots and five seconds of new work.
The [comparison client](../run.py) checks every status, length and body.
The first six rows simulate 10 ms outbound and 10 ms inbound. The last
two use ordinary loopback without those sleeps. Each row served every
client at least once. The last column includes retries.

| Run | Clients | Checked / attempted | Empty / reused | Pending fresh | Last first success, ms |
|---|---:|---:|---:|---:|---:|
| [Round 1](trials.jsonl.gz) | 9 | 584 / 584 | 0 / 515 | 0 | 172.05 |
| Round 1 | 16 | 590 / 592 | 2 / 461 | 0 | 485.98 |
| Round 2 | 9 | 571 / 573 | 2 / 493 | 0 | 147.32 |
| Round 2 | 16 | 620 / 622 | 1 / 477 | 1 | 513.95 |
| [Independent repeat](review.jsonl.gz) | 9 | 489 / 490 | 1 / 420 | 0 | 176.09 |
| Independent repeat | 16 | 495 / 496 | 1 / 387 | 0 | 497.21 |
| [Direct](direct.jsonl.gz) | 9 | 581 / 581 | 0 / 525 | 0 | 120.63 |
| Direct | 16 | 862 / 863 | 0 / 670 | 1 | 318.17 |

Round two's pending GET drained at 4,992.64 ms. The client stopped
waiting at 6,000.95 ms. A worker reached dispatch at 6,005.20 ms.
Releasing other sockets at the cutoff can free capacity. A later
dispatch cannot turn a pending outcome into a checked reply.

Reviewer `async_docs_check` replayed all ten trials and passed 13
trace tests from an archive of 20d423c4. A fresh run with the same
binary reproduced one empty reuse in each timing class. The
[original two misses](../trials.jsonl) lack server timestamps.
Their cause remains unknown.

## Can the observer distinguish the cases?

Three controls first fill eight slots, giving the oldest peer a 15 ms
head start. The listener must record holding the ninth connection.

* **Prompt** schedules a return on the oldest socket after 10 ms.
  Both rounds completed all ten GETs. The waiter finished at 223 and 235 ms.
* **Late** delays the same write another 250 ms. Both rounds retired
  the oldest peer between due and write and gave the waiter a reply.
* **Cutoff** gives the ninth reader a 15 ms timeout. Neither got a
  reply in the window. Both reached dispatch later. Removing that
  dispatch in a [test](test_replay.py) preserves the pending result.

The [temporary patch](native.patch) records accept, waiting for a
slot, dispatch just before the handler, a successful handover claim
and idle retirement after the last readiness check. Retirement is
a decision. Logging it adds work before close. No packet arrival,
handler completion or response write is inferred from these events.

[Capture](capture.py) matches the client port to one socket on the
same listener, rejects ambiguous joins and saves sequential peer IDs
and relative monotonic nanoseconds. [Replay](replay.py) uses one
outstanding GET per peer, verifies the event order and reconciles
per-client totals. It distinguishes an unfinished connect from waiting
for a reply. A missing event alone cannot rule out eventual dispatch.

[Lean](Timeline.lean) assumes a common clock, the same attempt and
delivery no earlier than write start. Under those assumptions an
earlier retirement precedes any delivery or receipt. A counterexample
allows delivery on either side of a later decision even after local
write completion. The theorem covers ordering. The instrumentation,
Python join and native scheduler remain trusted.

## Replay or capture

From the repository root with the [toolchains](../../../../../../docs/guide.md)
installed, replay requires no running listener.

```sh
source env.sh
t=tests/server/admission/handover/comparison/trace
mod=tests.server.admission.handover.comparison
m=$mod.trace
python -m "$m.replay" "$t/trials.jsonl.gz"
python -m "$m.replay" "$t/review.jsonl.gz" --rounds 1
python -m "$m.replay" "$t/direct.jsonl.gz" --rounds 1 --no-app-delay
python -m unittest "$mod.test_client" "$mod.test_report" "$m.test_pending" "$m.test_replay"
lean -DwarningAsError=true "$t/Timeline.lean"
```

For a fresh run use Linux x86-64, Python 3.12 and native Rattle.
Library at 31166ce9. The recorded build reused cached helper trees
and the audited Bazel action graph. Rebuilding the patched library
and hello with the probe helper yielded the same verdict bytes,
SHA-256 `3a9867c7690253ca808200f9b9ae3e17dfb7d8ef5e6b050e5bc374f93c2aff3b`.
A clean bootstrap remains separate.

```sh
job=$(mktemp -d)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :hello)
python -m "$m.native" "$job/rattle"
python tools/netns.py python -m "$m.capture" "$job" "$job/trials.jsonl.gz"
python -m "$m.replay" "$job/trials.jsonl.gz"
```

This host denied network namespace creation. We used ephemeral ports
on shared loopback without the launcher. The shared CPUs, logging and
simulated travel limit comparisons. **The isolated network repeat
is open.** On a private loopback with measured 10 ms packet delay each
way, pass `--no-app-delay` to capture and replay to avoid double counting.
That option runs only the two mixed workloads. It neither configures
the network nor certifies its delay. Keep the measured network settings
with the run. The direct rows above had no packet delay configured.
