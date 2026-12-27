# Can all 128 busy clients finish when a new one arrives?

[Issue #341](https://github.com/davidfowl/wirelab/issues/341) ·
[Connection policy](../../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first) ·
[Original workload](README.md#criteria-set-before-capture)

Each client verifies a first reply and 40 follow-ups. The first follow-up
is immediate. Later sends follow a requested 30 ms pause. After a 200 ms
delay another client joins the queue. All 128 original clients must overlap
its arrival. Every launch needs 5,248 incumbent replies and the extra
reply. An unannounced EOF, skipped send or missing observation fails.
A busy listener has a progress requirement. The one-second deadline
applies separately when silent connections can make room.

## What happened under pressure?

**16 of 16 launches passed** with the stricter ordering checks at
[0f89f69f](https://github.com/davidfowl/wirelab/tree/0f89f69f). We ran
each placement twice in reverse order, with and without worker events.

| Metric | [First checkout](results/ordered.jsonl) | [Independent checkout](results/ordered-repeat.jsonl) |
|---|---:|---:|
| Existing clients' replies | 41,984 / 41,984 | 41,984 / 41,984 |
| Announced closes / reconnects | 18 / 18 | 20 / 20 |
| Unannounced EOFs / skipped attempts | 0 / 0 | 0 / 0 |
| Verified waiting replies | 8 / 8 | 8 / 8 |
| Waiter start to verification | 2.589–58.312 ms | 2.678–32.533 ms |
| Waiter start to accept, traced only | 2.980–57.134 ms | 2.322–14.666 ms |
| Accept to verification, traced only | 0.691–5.666 ms | 0.355–10.201 ms |
| Longest client pause before a send | 426.004 ms | 226.586 ms |
| Incumbent send to verification, range of launch p99s | 11.248–318.298 ms | 4.448–185.519 ms |

The pause includes the requested sleep and client scheduling. It does
not measure server idle time. In the launch with the longest pause, p99
sleep overshoot reached 364.924 ms. The 318.298 ms reply p99 came from a
different launch. The high tails remain relevant to sustained load.

All eight traced launches saw the positive queue poll on the direct
handover path and matched 5,249 dispatches and completions each. There
was no failed follow-up to attribute to a retirement. The earlier
[six losses in 32 launches](../busy_gap/) remain recorded. Three lacked
worker events. This result cannot reconstruct those events or establish
progress for every schedule.

In the [separate checks](results/ordered-silent.jsonl), the new client
behind 128 silent peers finished in 12.672 and 8.162 ms. Behind 127
partial requests and one idle peer it finished in 190.682 and 210.237 ms.
Both runs rejected the 10 ms control under the original 100-tick rule
at 17 and 18 ticks. [Earlier controls](results/silent.jsonl) failed as
expected at 20 and 15 ticks.

## What failed on the original check?

[All eight launches at c50acb2e](results/before-reuse.jsonl) failed
qualification. Four could not connect to the process meter. The default
AOT-ready example disables startup hooks when running its DLL under the
JIT. The [meter configuration](reuse.py) enables only that switch in a
temporary copy. The first checkout kept the same ordinary application
and library hashes.

The other four launches completed all replies but lacked the required
pressure observation. The [old probe](../busy_probe.py) watched the
timer. A [finished reply](../handover/) can also notice a waiting client.
The probe now labels that positive poll separately. Each traced launch
must see a poll between the waiter's start and accept, with all 128
original slots occupied. The previous owner must release the waiter's
slot before that accept. Ordinary runs check overlap from the client
side and measure the process. They cannot identify a worker decision.

## One client can use several sockets

Suppose a client sees this sequence during the run.

| Request | Socket | Verified reply | Next step |
|---|---|---|---|
| 0 | A | 200 | Keep A |
| 1 | A | 200 with Connection close | Read EOF, connect B |
| 2 | B | 200 | Keep B |

The [client](../../../library/idle_slots.py) records verification before
reading EOF and reconnecting. The [join](reuse.py) assigns request 1
to A even when B is accepted before the client finishes recording the
reconnect. Every dispatch must fall between the matching send and
verification. The server can log write completion after the client has
verified its bytes. It must still log completion before dispatching the
next request on that socket. The closing flag must match. A repeated
port makes the run ambiguous. A lost replacement cannot inherit an idle
retirement recorded on the original socket.

[Lean](Reuse.lean) proves that the forward assignment emits exactly one
owner per exchange. For any valid request index that owner equals the last
replacement **strictly before** the index, or the original port if none
exists. The [Python checks](test_reuse.py) compare the implementation
with this prefix rule on 256 schedules. The theorem assumes a faithful
ordered list of changes. The checks trust the clocks, instrumentation,
client verifier and Python execution.

## Why repeat the independent run?

The [first run](results/reuse.jsonl) and [independent repeat](results/reuse-repeat.jsonl)
at f8284d29 passed with 15 and 16 announced reconnects. Reviewer
`admission_gap_reviewer` then showed two changes that escaped replay.
Moving B's accept before verification of A's closing reply passed. Moving
a write completion past the next dispatch on A also passed. Both now fail
in [0f89f69f](https://github.com/davidfowl/wirelab/commit/0f89f69f).
We repeated the measurements because aggregate counts cannot establish
the missing order.

## Reproduce

Linux x64, SDK 11.0.101, runtime 11.0.1, Lean 4.19.0. We used two CPUs
on the same host with exclusive test-port access. Each checkout built its
own binaries. Their hashes differ. These are source-level repeats on the
JIT. Machine load, logging and the startup hook can affect scheduling.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4
export GITHUB_SHA=$(git rev-parse HEAD)
out=$(mktemp -d)
m=tests.server.admission.qualification
dotnet build examples/csharp -c Release --disable-build-servers
taskset -c 0,1 python -B -m "$m.progress" csharp "$out/paired.jsonl"
taskset -c 0,1 python -B -m "$m.silent"
```

The live commands retain aggregate observations. Private socket histories
are temporary. To replay archived totals, altered traces and the proof
from the repository root, run

```sh
dir=tests/server/admission/qualification
python -B -m unittest discover -s "$dir" -t .
lean "$dir/Reuse.lean"
```
