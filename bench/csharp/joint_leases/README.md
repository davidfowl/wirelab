# What stays charged after a canceled write?

**A canceled connection can return its response buffer while the producer
still owns the request body.** In [#216](https://github.com/davidfowl/wirelab/issues/216)
we paused four such producers. The last large response buffer had
returned to the pool and the four serving tasks were canceled. Only
2,050 of 4,100 request bytes were available. Each producer could still
read its upload. Finishing the producers restored all 4,100 bytes.

This combines the [shared budget checks](../../../tests/server/admission/budget_adapter)
with the [held chunk observer](../held_chunks) on the same connections.
No library change is needed for these schedules.

## Reproduce

Use .NET SDK 11.0.101 and Lean 4.19.0 from the repository root.
Replay works without rebuilding .NET. Use `--capture ../new-joint`
to keep a fresh run in a new directory. Use `--reproduce` at this
revision for an exact comparison, including executable identities.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
d=bench/csharp/joint_leases
m=bench.csharp.joint_leases
lean "$d/Joint.lean"
python -B -m "$m.run"
python -B -m unittest "$m.test_run"
python -B -m "$m.run" --reproduce
```

## One wave, two resources

[Eight hosted connections](Program.cs.in) each send a one-byte POST
followed by a pipelined GET. All share one
[RequestBodyBudget](../../../src/csharp/RequestBodyBudget.cs).
Even indices declare one byte. Odd indices use chunked framing, so
[the server](../../../src/csharp/Server.cs) reserves the configured
1,024-byte maximum for each. All eight handlers produce a generated
response chunk. Each transport holds that write pending.

Here is the start and end of wave 0 in the [capture](results.csv).
Free bytes come from the public budget counter. Held KiB counts large
response arrays. The last two columns report independent admission
attempts at the same checkpoint.

| Checkpoint | Free bytes | Held KiB | GET handlers | 1 byte | 1,024 bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| All eight writes pending | 0 | 768 | 0 | 503 | 503 |
| Cancel 1, 2, 4 and 7 | 0 | 768 | 0 | 503 | 503 |
| Release transport 1, keep producer 1 paused | 0 | 704 | 0 | 503 | 503 |
| Release transport 0 and finish its GET | 1 | 640 | 1 | 200 | 503 |
| Release transport 2, keep producer 2 paused | 1 | 512 | 1 | 200 | 503 |
| Finish transport 5 and its GET | 1,025 | 448 | 2 | 200 | 200 |
| All eight writes settled | 2,050 | 0 | 4 | 200 | 200 |
| All four canceled producers finished | 4,100 | 0 | 4 | 200 | 200 |

The driver releases writes in order 1, 0, 2, 5, 7, 6, 4, 3. The four
canceled producers stop in a finally block after awaiting the write.
We let them finish in reverse release order and wait for each refund.
[The response writer](../../../src/csharp/HttpResponseBody.cs) joins
a pending transport write before disposing its buffer.
[The reservation](../../../src/csharp/ServerApplication.cs) follows
a pending application task even when the caller stopped waiting for it.

At each of 56 checkpoints the [admission probe](Probe.cs.in) sends two
sequential requests on fresh hosted streams. It withholds the body
until it sees an exact flushed 100 Continue. Across 112 attempts, 80
received 100 then an exact 200 echo. The other 32 received 503 without
an interim response, body read or handler call. Each probe leaves the
available credit unchanged.

## Why the same credit can accompany twice as much response storage

The first two waves swap the two payload sizes between pairs of writers.
In wave 2 every response contains 65,528 payload bytes. Four hex digits
and two CRLFs bring that to exactly 65,536 bytes, or 512 KiB across
eight arrays. Wave 3 adds one payload byte per writer. Each now holds a
131,072-byte array, totaling 1 MiB. Both waves exhaust exactly the same
logical request budget with eight bytes of actual request content.

[The observer](../held_chunks/Rentals.cs.in) checks shared byte pool
rentals of at least 64 KiB, live identities, write completion and returns.
It rejects ambiguous identities. These are leases in a particular runtime.
Arrays can stay in the pool after return. Small buffers, application
allocations, socket queues, resident memory and other listeners remain
outside the measurement. Keep [#4](https://github.com/davidfowl/wirelab/issues/4)
open.

## What would slip through?

[The runner](run.py) checks [one driver and four library hashes](builds.json).
Reviewer `replay151` rebuilt bc19640 in another checkout. Both files
matched byte for byte. The reviewer also showed that swapping library
hashes passes structural replay. Only a trusted rebuild can check the
assignment. The new `--reproduce` mode compares the whole manifest
and CSV against a fresh capture. Other revisions can change the hashes
even when the observed behavior agrees. The current manifest covers the
[cancellable writer](https://github.com/davidfowl/wirelab/commit/3770b05de00614211941558845899b3c16f39ba5).
The previous [manifest](https://github.com/davidfowl/wirelab/blob/e26f61c906afb525c6cefbc163cc296f94aeeffc/bench/csharp/joint_leases/builds.json)
used the earlier writer. The 56 rows stayed byte-for-byte identical.
The early-return control changes the first matching segment write, where
a generated chunk owns its array. The overload exercised here takes a
length and a fill callback. There is no per-write cancellation token.

* Giving each connection its own budget failed the first free-byte check.
* Refunding without waiting for the producer failed at write 1.
* Returning the array before the write settled caused aliasing in the
  initial probe. Checking pool ownership after each new pending write
  now catches the missing lease before another writer can rent it.

[Lean](Joint.lean) proves conservation for the two sums and checks the
effect of cancellation, transport completion and producer completion.
Replay instantiates the equations for all 56 snapshots. The tests also
alter a refund with matching admission answers, balance an early pool
return and add an extra successor. Lean rejects each altered observation.
The model assumes these eight indices, the two size classes, transport
completion before or with producer completion and the specified step
order. It trusts the capture and the mapping from C# events to steps.
It does not verify compiled code or intermediate states between samples.

## Can the totals identify the completed write?

In wave 2 each of the eight large arrays holds 65,536 bytes. After one
canceled transport returns its array, seven arrays still hold 458,752
bytes. All request credit is still in use. No successor has run.
`Joint.sameSnapshot` proves those totals fit both transport 1 and
transport 7. Only the live check of stream and array identities tells us
which write completed. The CSV replay assumes the prescribed order.
