# Who owns the request while the last response write waits?

[Rule](../../../../../../../spec/vigil/response_credit.vigil) ·
[Recorded marks](../../../../../../../spec/vigil/traces/response_credit.trace) ·
[Peer](Peer.cs) · [Experiment](../)

A handler has finished producing its response. The transport has not
finished writing the terminal chunk. Can the listener give the next
client the memory reserved for the first upload?

**Wait for the transport.** Cancellation asks it to stop. The pending
operation can still be using the request. In this test we hold the
transport even after cancellation, then let it observe its token.
The same lifetime rule applies when the write succeeds.

The [shared-budget tests](../../../../../../../tests/library/csharp/BodyBudgetChecks.cs)
set a four-byte budget. One POST reserves three. The second connection
asks for two. The available count and that second client's HTTP status
are independently observable through the public API.

| Checkpoint | Expected free bytes | What the peer can see |
| --- | ---: | --- |
| The first request is waiting for its body | 1 | The initial reservation is already in effect |
| The last write has started | 1 | The producer has finished |
| Cancellation requested, if selected | 1 | The transport still holds the write |
| Second connection attempts a POST | 1 | It gets 503 |
| Inside the transport just before completion | 1 | The second request has already been refused |
| Transport released and exchange settled | 4 | The terminal chunk was written only on success |
| A fresh POST retries | 4 after completion | It gets 200 |

## Which mistake would an ordinary write miss?

The model separates asking for cancellation from allowing the write to
complete. It records both. Five deliberate changes test the difference.

| Changed rule | Normal completion catches it | Cancellation catches it |
| --- | --- | --- |
| Release at dispatch | Yes | Yes |
| Release on cancellation | No | Yes |
| Release just before settlement | Yes | Yes |
| Keep the charge through the retry | Yes | Yes |
| Ignore cancellation on the terminal chunk | No | Yes |

The model has two actors and two admission attempts, with barriers at
the body read and terminal write. Each schedule uses a single fixed
three-byte body. The five-second guard comes from the test harness.
No property here asserts a service latency. The observations check
ordering and the values at the named checkpoints. They cannot rule
out a transient change between checkpoints. The trace records the
response suffix and budget **after** the serving task ends, in that
observation order. It cannot date an internal release precisely.

The peer checks zero handler calls for a refusal and one for an
accepted POST. It samples free bytes again inside the transport after
the competing POST and before the write checks its cancellation token.
The output must either stay unchanged or gain exactly the final chunk.
The test transport honors the token. These results cover the server
and that cooperating transport together. A transport that completes
a write despite cancellation could behave differently.

## What did the builds do?

Vigil explored 16 states in each of six scenarios and 17 in the
delayed-return scenario with reduction off. Each had one final state.
The [six traces](../../../../../../../spec/vigil/traces/response_credit.trace)
come from the hosted C# API. Both measured builds returned 503 during
the pending write and 200 after settlement on both schedules. The
deliberately altered build reported four bytes free and returned 200
too soon on both schedules. Vigil rejected those observations under
the original rule. CI checks the recorded outcomes on every replay.

## Replay

From the repository root with Blood on PATH, run the full suite or
inspect this model with the built tool.

```bash
bash scripts/ci/vigil.sh
vigil/bin/vigil check spec/vigil/response_credit.vigil --no-reduce
vigil/bin/vigil mutants spec/vigil/response_credit.vigil
vigil/bin/vigil judge spec/vigil/response_credit.vigil spec/vigil/traces/response_credit.trace --unit ns
```

For new traces use the [measured pair](../commands.md), including
its trials manifest. The [driver](run.py) checks the hashes of the
managed inputs and builds a third control that returns the reservation
just before dispatch. All three use the same hosted transport and the
same public server API. Times are relative monotonic nanoseconds.
This runs the JIT DLLs used as compiler inputs. It does not trace the
native machine code.

```bash
python -B -m bench.deployment.footprint.idle.session.after_fields.vigil.run "$work" "$work/fresh.trace"
```
