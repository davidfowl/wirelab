# Can the session wait for fields without a second frame?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Commands](commands.md) · [Vigil model and traces](vigil/)

**Keep the shipping loop.** The [earlier split](../) saved idle memory
but cost 419.375 bytes per GET when a read suspended inside Host.
Moving the split later eliminated that increase. Waiting for a POST
body or its reply now costs an extra **207.125 bytes per request**.

## What moved?

In the [private export](edit.py) Session reads the fields, advances
the request quota and reserves capacity. FinishExchange handles the
body and response. Session waits for that result and keeps the
reservation until its existing cleanup runs. A false result ends the
loop. The public request and response APIs are unchanged.

| When the read waits | Shipping Session | Earlier split | After fields |
| --- | ---: | ---: | ---: |
| Idle, bytes in Session | 448 | 144 | 360 |
| After G, bytes in Session and any new helper | 448 | 560 | 360 |
| In Host, allocated B/GET | 580.125 | 999.500 | 579.250 |

The first two rows count live continuation sizes on the JIT. The last
counts allocation over 64 GETs per connection in a separate controlled
stream. The earlier split column is historical. It was not timed here.

The [heap census](heap/) checked 16,000 GETs. It found no helper
between the first G and the next read. Two idle peers in one launch
still held input arrays. The zero-retention target failed. Whether
those waits lasted as long as [previously observed](../../duration/)
is unknown.

## Does the application have to wait?

In the [GET trials](trials.csv), the candidate tied stock at
289.250 B/GET with no suspended reads. It saved 0.875 B/GET with
either read or both suspended. Stock and its identical repeat matched
on allocations. Process CPU included the driver. When just the field
read waited, median CPU was 1,645 / 1,952 / 1,765 ns/GET for stock,
candidate and repeat. The headers improved on allocation alone.

The [echo application](io/) isolated POSTs on the two DLLs supplied
to the Native AOT compiler. Waiting for the response write alone
raised allocation from 836.125 to 1,043.250 bytes per POST. Waiting
for the body instead, or for both, incurred the same increase.
A complete request and an immediate write hid the cost. All 4,718,592
measured GETs and 4,718,592 measured POSTs passed these stream tests.

## What guards the split?

The [managed checks](../check.py) passed on both builds, including
cancellation, request and response deadlines, write lifetime, shared
body budgets, handoffs, slot retirement and progress. Limiting admission
to four slots failed the 16-handler control as intended. The pinned
consumer tests emitted 20 CS8632 annotation warnings. Each native host
passed 535 EOF cases and 45 field and reuse GETs.

The [instruction check](verify.py) follows the two calls that matter
when deciding to reuse the connection. The helper must report success
and the next quota check must admit another request. It also checks
the parser call sites and the outer cleanup region that releases the
reservation. Lean checks the extracted quota methods, including the
1,000-request limit. The checker trusts the decoder, named locals,
await semantics and normal cleanup. It cannot prove identical exception
behavior or the emitted native machine code. The other shipping caller
proofs have not been transferred to this experiment.

[Vigil](vigil/) asks a different question. Can another upload use those
reserved bytes while the response is still waiting, even after a
cancellation request? The model checks both schedules and five
deliberate mistakes. Observations from two hosted connections test
the amount available and the HTTP result of a competing request.

## Does the smaller frame reduce Native AOT memory?

[Each launch](trials.jsonl) used 1,000 senders and 1,024 slots. Each
sender made one warmup GET, 96 paced GETs 50 ms apart, then one reuse
GET. All 2,156,000 responses passed across 18 ordinary and four
diagnostic launches. All 2,112 wave classifications agreed with Lean.
There were no throttled periods in the measured groups.

| Median of six ordinary runs | Stock | After fields | Identical stock repeat |
| --- | ---: | ---: | ---: |
| End process PSS, MiB | 15.18 | 15.80 | 15.42 |
| PSS after drain, MiB | 15.57 | 16.25 | 15.60 |
| Server CPU, µs/paced GET | 12.09 | 11.40 | 12.34 |
| Server CPU including setup, µs/GET | 13.47 | 12.38 | 13.68 |
| Client CPU, µs/paced GET | 17.52 | 15.43 | 16.80 |
| GET/s at this pace | 20,147 | 20,154 | 20,146 |
| Dispatch p99, ms | 20.70 | 21.70 | 22.48 |
| Exchange p99, ms | 25.47 | 21.77 | 23.08 |
| Scheduled p99, ms | 43.99 | 46.98 | 60.76 |
| Total late waves | 16/576 | 9/576 | 11/576 |

Each round compares the candidate with the mean of its two controls.
All six launch orders ran once. The median paired change in end PSS
was +0.11%. It fell below both controls in three rounds. The target
requires six. After drain the change was +0.98%, also three of six.
Server CPU passed the paired target at −1.81% paced and −4.82%
including setup. Identical control runs differed by up to 33.46% in
paced CPU. Dispatch delay counts toward scheduled latency. These
fixed-rate runs cannot establish a speedup or maximum throughput.

On separate diagnostic builds the collected heap with open sockets
was 2.960 and 3.007 MiB for the candidate versus 3.029 and 3.080 MiB
for stock. Allocation overlapped at 410–412 B/paced GET. A smaller
live frame alone did not predict lower process memory. A next design
should try reducing the locals that survive an await inside Session
and rerun both suspended reads and writes before measuring sockets.

## Independent replay

In a fresh export of [4674e1e4](https://github.com/davidfowl/wirelab/commit/4674e1e4),
`admission_gap_reviewer` replayed the stored GET, POST, heap and socket
measurements, including the failed idle and process memory targets.
Using the existing Vigil binary, the reviewer reproduced the original
four deliberate mistakes and six trace judgments. The measured library
hashes matched the compiler input manifest. This replay did not rebuild
the servers or repeat the traffic.

The reviewer identified an unobserved interval after refusal. The
[revised peer](vigil/) samples the budget again inside the transport,
counts handler calls and checks the exact change to the response. A
fifth deliberate mistake tests the extra observation.

On [e72e3d5e](https://github.com/davidfowl/wirelab/commit/e72e3d5e)
the same reviewer replayed all seven scenarios, five mutations and
six recorded traces. Both schedules caught a return just before
settlement even though the second client still got 503.
