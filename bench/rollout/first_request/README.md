# When does the server owe the first reply?

A successful send tells the client its operating system took the bytes.
The server may still be waiting to read the head when shutdown closes
admission. On an accepted socket the old process owns that decision.
Its replacement can take work still in the listen queue.

**In 80 of 120 trials the client finished writing a complete GET before
we requested stop, then got no reply.** None of those 80 had a recorded
handler call. This can satisfy the [shutdown contract](../../../spec/SHUTDOWN.md#where-the-rfc-ends)
while missing the stronger goal of uninterrupted service.

## What happened to the seven earlier GETs?

[The continuous run](../receipts/) saw seven new connections receive
no first reply across five swaps. Two were during replacement and five
during rollback. The driver waits for one request to finish or fail before
reconnecting. In every case the **same client** had already connected
again before the supervisor collected the old process's report. It had
therefore observed its loss before the replacement even launched.

For example, in the Rattle run, client 19 observed connection 386 open
11.78 ms after the supervisor requested stop. It had connected again
on 394 by 29.22 ms. The supervisor collected the old report at 136.14 ms.
[Replay the seven windows](history.py) to see these bounds for every
client. The actual send, accept, admission, dispatch, close and failure
times are unknown. The new schedules below cannot fill those missing events.

## What can we isolate on the same binaries?

We launched a process for each target using both builds from
[#272](../receipts/#reproduce). We queued the target connection before
launch and waited for the Linux accept queue to empty. One series sent
the first GET then. The other waited for a separate readiness GET to
complete on that same server before sending on the target connection.

The cells below show **missing replies / attempts**. Each cell combines
ten trials per revision. The measured interval between the client send
returning and the supervisor starting to signal stop in the send-first
series was 1.4–15.1 microseconds. This deliberately narrow interval
exercises ordering. The counts cannot estimate failure rates or rank
servers by reliability.

| Process | Send then signal stop | Signal stop then send |
| --- | ---: | ---: |
| [C#](samples/csharp.jsonl) | 20/20 | 20/20 |
| [C# after readiness](samples/csharp-primed.jsonl) | 19/20 | 18/20 |
| [Blood](samples/blood.jsonl) | 9/20 | 16/20 |
| [Blood after readiness](samples/blood-primed.jsonl) | 14/20 | 14/20 |
| [Native Rattle](samples/rattle.jsonl) | 10/20 | 19/20 |
| [Native Rattle after readiness](samples/rattle-primed.jsonl) | 8/20 | 14/20 |

All 240 sends completed. Of the 181 missing replies, 13 ended in
a reset and 168 in EOF. No target handler ran for any of them. Each
of the other 59 returned the expected status, build, query, body
length and EOF. Starting the signal does not close the server gate
instantaneously. A reply after the signal alone cannot show an admission
after gate closure.

### Which events can we trust?

| Observation | What it establishes in this experiment |
| --- | --- |
| Client connect returns | A handshake completed. We check the expected queue size before launch. |
| Queue falls to zero | With just the child accepting and the target still open, this bounds accept from above. The child can still be preparing to read. |
| Client finishes sending | The full head was handed to the local socket. No server read is implied. |
| Client observes 100 Continue | The request crossed the admission gate under the local contract. Ordinary GETs have no comparable interim witness. |
| Probe reports handler calls after drain | There is one target per process. In the primed series we subtract one call for the independently validated marker, assuming one dispatch for that marker. |
| Client sees a full final reply and EOF | The target received its response on the original socket. No reconnect or retry can count. |

Each of four controls ran 12 times, once for each build and startup
condition. All 12 ordinary GETs without a concurrent stop finished.
All 12 incomplete heads closed with zero target calls. In the admitted
control, the probe explicitly accepts a one-byte GET body for this
experiment. We waited for 100 Continue, signalled stop, waited 25 ms
and supplied that byte. All 12 returned a valid final response. The
wait cannot prove when the server processed the signal. Finally, a
relay withheld 12 complete responses. The check detected a handler
call without a client reply every time.

### Which schedule does the model explain?

[The TLA+ model](model/) finds two counterexamples while preserving
the accept queue and completing admitted work. One puts the first
connection after the signal, consistent with the earlier time bounds.
The other puts accept and send before the signal, as in the isolated
send-first test. The isolated stop-first test accepts **before** the
signal too. Neither live schedule runs a replacement. The model checks
the additional step where a replacement answers a separate marker.

A bounded preparation phase could let a host stop accepting on A
and start B before closing A's request gate. [#274](https://github.com/davidfowl/wirelab/issues/274)
tracks this proposal. It adds time before shutdown. The original stop
deadline and prohibition on late admissions must still hold.

## Reproduce

From the repository root, use the [toolchains](../../../scripts/setup-toolchains.sh)
and the pinned TLC jar. Tests assert the archived misses. Running the
continuity check directly must return nonzero for all six files.

```sh
source env.sh
python -B -m bench.rollout.first_request.history
python -B -m unittest bench.rollout.first_request.test_history bench.rollout.first_request.test_replay
python -B bench/rollout/first_request/model/check.py
python -B -m bench.rollout.first_request.replay bench/rollout/first_request/samples/csharp-primed.jsonl
```

For live trials build the [receipt probes](../receipts/#reproduce).
Use their shell variables below on a Linux host with isolated loopback
and run one command at a time. Add `--prime` and use fresh filenames
for the second series. The measured host had a four-CPU quota with
`DOTNET_PROCESSOR_COUNT=2`. It denied network namespace creation.
Each trial used a new loopback port assigned by the kernel.

```sh
python -B -m bench.rollout.first_request.live 'C#' "$work/dotnet/5797e8e3/$cs" "$work/dotnet/059bf75c/$cs" "$work/first-csharp.jsonl"
python -B -m bench.rollout.first_request.live Blood "$work/blood-5797e8e3/$blood" "$work/blood-059bf75c/$blood" "$work/first-blood.jsonl"
python -B -m bench.rollout.first_request.live Rattle "$work/rollout-o" "$work/rollout-n" "$work/first-rattle.jsonl"
```

Each archive starts with the server and binary hashes. Each subsequent
line contains the build, schedule, monotonic supervisor observations
in nanoseconds from trial start, final handler count and observed
response bytes. For the relay control, `wire` is the withheld response
and `client_eof` records the downstream outcome. In a primed trial
`marker` holds the separate readiness reply. The collector requires
a clean drain before emitting a row. Missing rows fail replay.
