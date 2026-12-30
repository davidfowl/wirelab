# Can a replacement answer before its predecessor exits?

[All three archived servers](drain/) also answered on a rebound port
while the outgoing process held an upload and two blocked writers.
That schedule deliberately observes a refusal between binds.

**Yes. One client needed it to.** A accepts an upload and sends
`100 Continue`. The uploader needs the result of a second GET before
it can send the body. That GET is waiting in the supervisor's TCP queue.
If B waits for A to exit, A cannot drain before the deadline.

```mermaid
sequenceDiagram
    participant U as Upload client
    participant A as Process A
    participant S as Supervisor
    participant B as Process B
    participant Q as Queued client
    U->>A: POST /2 on a reused connection
    A-->>U: 100 Continue
    S->>B: Check GET /0 on a private socket
    B-->>S: Reply and private drain complete
    S->>A: Stop accepting
    A-->>S: Cancellation returned
    Q->>S: GET /5 on the shared listening socket
    S->>B: Permit accepts
    B-->>Q: Reply on that original connection
    Q-->>U: Upload can proceed
    U->>A: abc
    A-->>U: Final reply, then drain
```

The [bounded model](model/) found the circular wait. Its trace led to
three live schedules on the [public .NET 11 library](Host.cs).

| Supervisor decision | What happened in each of four trials |
| --- | --- |
| Permit B after A cancels accepts | B answered the original queued GET. Only then did the client finish the upload. A handled that POST once and drained. |
| Wait for A to exit | The five-second grace timer broke the wait. The uploader saw EOF without a final status and no POST handler entry. The queued GET still succeeded after 5.10–5.21 seconds. |
| Veto B after the private GET | B received no public requests. A served both clients, including the GET sent after B exited. |

The timer is absent from the model. It lets the system move again by
aborting one operation. A check of final handler and reply **totals**
alone could miss this loss. Neither count includes that upload.
[Replay](replay.py) requires the original attempt, grant, EOF, absence
of dispatch and missing final reply in the expiry control.

This is the [local ownership rule](../../../spec/ACTIVATION.md).
The host preserves the backlog. The accepted connection stays with A.
A new process cannot take over a partially read HTTP message.
Cancellation returning is an observed barrier in this schedule. It
does not rule out a race with an accept already in progress.

## Where does a private GET help?

The [fresh-process experiment](../../../tests/server/shutdown/slot_start/front/cold/)
found a shorter client wait but a longer startup including preparation.
Here A keeps serving while B starts. We used the same inherited socket
across two revisions in both directions. In all three timed modes the
upload client sends its body after the burst queues, independently of
the GET reply. The three dependency controls above are separate.

- **Serial** starts B only after A finishes serving. The first series
  waits for process exit. The repeat starts B on the drained signal,
  leaving A's JSON reporting and process exit off the critical path.
- **Staged** starts B before stop, holding it at a command pipe. Its
  first HTTP exchange is on the shared socket.
- **Warm** also completes a private GET and closes that listener before
  the supervisor tells A to stop. Both staged policies allow B to
  accept without waiting for A's final upload report.

### 128 queued GETs and POSTs

Medians in milliseconds. Each cell shows the [first series](exit.jsonl)
then the [repeat](drain.jsonl). We changed only the serial launch rule
on repeat. All three modes ran again.

| Interval | Serial | Staged | Warm |
| --- | ---: | ---: | ---: |
| Queue offered to first send | 0.27 / 0.24 | 0.27 / 0.36 | 0.28 / 0.27 |
| First send to handler entry | 225.84 / 196.56 | 90.96 / 134.49 | 12.40 / 10.04 |
| First send to complete reply | 240.10 / 211.86 | 102.69 / 146.79 | 12.81 / 11.16 |
| Queue offered to last handler entry | 260.64 / 240.39 | 153.37 / 184.87 | 58.06 / 68.37 |
| Supervisor starts replacement work to first queued reply | 262.76 / 238.00 | 167.10 / 213.51 | 160.75 / 216.59 |
| First send to reply, worst of 12 | 342.98 / 375.50 | 203.57 / 357.29 | 22.46 / 39.13 |

With just **one queued GET**, the client waited 236.28 / 179.25 ms
in serial, 92.10 / 101.28 ms staged and 2.12 / 3.53 ms warm.
Across both queue sizes, directions and series the warm first client
waited less than staged in 48 of 48 matched comparisons. The last
handler also entered earlier in all 48. Including preparation, warm
beat staged in only 19 of 48. Match on direction, order block and
queue size. These are counts of paired observations on a shared host,
without a confidence level or a release budget.

### What did serving both generations cost?

Medians for the 128-client burst, first series / repeat.

| Measurement | Serial | Staged | Warm |
| --- | ---: | ---: | ---: |
| Pre-stop resident memory, MiB | 36.75 / 36.72 | 62.61 / 62.56 | 73.78 / 73.85 |
| Combined server CPU, ms | 479 / 538 | 453 / 572 | 456 / 636 |
| Combined managed allocations, KiB | 3,761 / 3,763 | 3,762 / 3,761 | 3,990 / 3,991 |
| Driver CPU, ms | 26.24 / 23.93 | 22.64 / 24.88 | 25.25 / 28.06 |

The supervisor reads each live process's Linux VmRSS immediately before
stop. This adds shared pages twice and misses peaks. Only A exists then
in serial. In the repeat A's report may overlap B after that sample.
The CPU and allocation totals include process startup, HTTP work and
drain through sampling, excluding final JSON generation. Driver CPU
covers the replacement interval including client work and reporting.
Run-to-run CPU variation precludes a general efficiency claim.

The [nginx reload sequence](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_process_cycle.c#L245-L265)
starts workers before signalling old ones. Its
[worker test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/worker_channel.t#L65-L89)
observes shutdown. [Caddy](https://github.com/caddyserver/caddy/blob/5d7ae8cad6598afddddab8fe68dcae058d67b0d6/caddy.go#L362-L375)
also starts the replacement before retiring the old configuration.
We read these sources to choose the overlap comparison. We did not
run those servers here or copy their timing policies.

## What did we count?

The supervisor binds one nonblocking TCP socket per trial. A and B
receive duplicate descriptors. Each trial starts two fresh processes
with the same [host](Host.cs) and different [library builds](build.py).
`on` goes from [5797e8e3](https://github.com/davidfowl/wirelab/commit/5797e8e3)
to [51db3972](https://github.com/davidfowl/wirelab/commit/51db3972).
`no` reverses them. There are six permutations of the three policies
per direction and queue size in each series. The 144 timed switches
checked all 9,864 public responses. Twelve controls added 60 public
attempts, including the four interrupted uploads. The 60 private GETs
are separate.

| ID | Request |
| --- | --- |
| 0 | Optional private readiness GET on B |
| 1, 2 | GET then POST with Expect on one A connection |
| 3, 4 | GET then POST on a second A connection during preparation |
| 5 and up | One new connection per queued request, alternating GET and POST |

Each POST body is `abc`. The response echoes generation, ID, method
and body length. [The driver](run.py) validates each response, checks
EOF and joins each handler entry to the matching attempt. It never
retries. The first JSON line stores host and library SHA-256 hashes by
generation. Each request row contains ID, intended offer, actual send,
handler entry, complete read and generation. Times are nanoseconds from
one monotonic origin per trial. The emitter must finish successfully
before replay. A successful archive alone cannot authenticate a build.

The burst shares one intended offer instant. The driver connects and
writes each request in sequence, then allows B to accept. This makes
queue buildup part of the first client's wait. Read times include
client scheduling and validation. In staged and warm runs the driver
observes the held POST reply **after** the queued replies. That read
order says nothing about the order in which the handlers ran.

In all 48 timed warm cases the supervisor sent the private GET before
sending POST 4. The client saw A's reply to POST 4 before B entered
the private handler. This shows that A served a request during B's
preparation. Simultaneous application execution and shared acceptance
by both generations were outside the experiment. We still need to
explain each unanswered attempt in the [continuous rollout](../) and
qualify resource limits with real applications. The original listener
startup cost in [#234](https://github.com/davidfowl/wirelab/issues/234)
remains open for hosts that cannot stage another process.

### Independent checks

At [4738e2e5](https://github.com/davidfowl/wirelab/commit/4738e2e5),
reviewer `cold_review` replayed both series and all five TLC checks
from a separate checkout. The reviewer found an impossible observation
that still passed. On a veto, the upload handler can run before the stop
acknowledgement. The driver can only read its reply afterwards. A
[regression](test_replay.py) failed on the original replay and now
checks that distinction. Both reports stayed identical.

The reviewer's nine smoke cases used a build inside a Git checkout.
All four DLL hashes differed from the archive. An external work
directory reproduced all four. [The build](build.py) now disables SDK
queries to the enclosing repository and Source Link generation for
these archived sources. The reviewer matched all four hashes inside
the checkout too. We repeated the nine cases with matching binaries
and the second serial policy. All builds used the same host and SDK.
Independent timing and clean-machine qualification remain open.

## Run it

From the repository root on Linux with .NET SDK 11.0.101, runtime
11.0.1, local TCP, Python, Git and the pinned TLC jar. The recorded
host had four CPUs of quota. The first block checks the current source
and both saved series. The second rebuilds both pinned revisions from
local Git history. Use a full checkout and a new work directory.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
m=bench.rollout.overlap
d=bench/rollout/overlap
python -B "$d/model/check.py"
python -B -m unittest "$m.test_replay"
python -B -m "$m.replay" "$d/exit.jsonl"
python -B -m "$m.replay" "$d/drain.jsonl" --after-drain
dotnet build "$d" -c Release
python -B -m "$m.live"
```

```sh
set -e
work=$(mktemp -d)
python -B -m "$m.build" "$work"
python -B -m "$m.run" "$work" > "$work/exit.jsonl"
python -B -m "$m.replay" "$work/exit.jsonl"
python -B -m "$m.run" "$work" --after-drain > "$work/drain.jsonl"
python -B -m "$m.replay" "$work/drain.jsonl" --after-drain
```
