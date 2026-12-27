# Which connection became idle first?

**Reply order alone can predict the wrong sockets to close.**
At 512 occupied places and 65 arrivals, the listener retired client 65
and kept 64 alive in both runs with a pause before the idle timestamp.
Client 64 finished reading first. Its worker recorded idle time *after*
65. Both runs
failed the existing client-order check. All 65 retirements in every
instrumented run followed server idle order.

This establishes one possible explanation for an order discrepancy.
It cannot explain the [earlier 63/65 miss](../#after-merging-the-client-changes)
or a [lost request on a busy connection](../#one-idle-waiter-does-not-predict-busy-reuse).
Those runs lack the server timestamps. Keep
[#303](https://github.com/davidfowl/wirelab/issues/303) open.

## Move one pause across one assignment

The [client](../../../../../tests/server/admission/handover/window/watch/batch/run.py)
connects each owner and checks its complete response before opening the
next connection. The [Blood worker](../../../../../src/blood/idle.blood#L22-L49)
has already sent the response when it checks for more input. If the
socket is quiet it records `visit.since`. The
[watch](../../../../../src/blood/room.blood#L724-L742) selects the
smallest eligible timestamp, breaking ties by the lower place. It
checks for readable data again before giving up the connection.

The [test builds](build.py) use the same candidate at
[3c170db6](https://github.com/davidfowl/wirelab/commit/3c170db6).
Two add a 45 ms poll wait on the first completed request at place 64.
Only the order of that wait and the timestamp assignment changes
between them. The workload and one-second threshold stay the same.

| Build | Highest client index closed, forward / reverse | Worst complete reply ms, forward / reverse | Client prefix |
|---|---|---|---|
| Plain candidate | 64 / 64 | 289.82 / 200.72 | Both pass |
| Trace only | 64 / 64 | 197.94 / 294.42 | Both pass |
| Pause before timestamp | 65 / 65 | 296.82 / 294.97 | Both fail |
| Pause after timestamp | 64 / 64 | 291.22 / 275.29 | Both pass |

Each row covers two launches. Every burst admitted 65 new clients,
closed exactly 65 incumbents and verified 512 additional GETs on the
447 survivors and 65 newcomers. A total of 520 arrivals and 4,096 reuse
checks passed. In the two failing captures, the closed
set was 0 through 63 plus 65. All other closed sets were 0 through 64.
These are zero-based client indices. The uninstrumented socket sweep
establishes set membership only.

| Before-stamp pause | Client 64 finished reading earlier by | Client 64 became idle later by |
|---|---:|---:|
| Forward | 1.364 ms | 43.911 ms |
| Independent reverse | 2.926 ms | 46.315 ms |

Reviewer `allocation_review` repeated the reverse order from a separate
archive of [3098094a](https://github.com/davidfowl/wirelab/commit/3098094a)
with the same four binaries. We independently compared all 65 retirements
against the initial 512 idle keys in all six diagnostic launches.

## How to check the observation

[Capture](capture.py) joins a client's local port to an accept, then
uses the place **and** its admission timestamp to follow that owner.
The port stays out of the saved rows. Each `owners` entry in client
order contains place, admission time, idle time and checked-reply time
in nanoseconds. The first confirmed selection snapshots eligible owners
under the table lock. Require every place present once, one completed
request apiece, every idle time at least 100 ms before the scan and
strictly increasing client receipt times.

Sort owner indices by (idle time, place). Compare the first 65, in order,
to `retired`, recorded after the final readiness check and retirement.
Sort the retired indices numerically before comparing with `closed`.
Keep the original `sockets` result separately. The diagnostic records
one initial snapshot. It cannot reconstruct turn boundaries or establish
progress while owners keep sending. Tracing under the lock changes timing.

[Lean](Order.lean) proves a conditional statement about a fixed snapshot.
Given distinct keys, complete coverage, equal counts and oldest-first
selection, the same set is picked by the client prefix exactly when
every key inside that prefix precedes every key outside it. It also
checks an inversion and a tie. The proof assumes the selection rule.
The actual listener, clock readings, event join and scheduler are outside
that proof.

## Could client 65 already have been idle?

In the trace and after-stamp runs, place 64 was marked idle before
the listener even recorded [admission](../../../../../src/blood/room.blood#L783)
for 65. In the two before-stamp runs, 65 had time to finish an entire
exchange before 64 recorded idle time. That makes 65 the older idle
connection even though 64 finished reading first.

A quick check for a fixed snapshot is to compare the **latest idle time
inside the prefix** with the **earliest admission outside it**. If the
first is strictly earlier, every outside owner necessarily became idle
later. Otherwise compare the actual idle keys, including ties. Overlap
alone cannot establish an inversion. A single pair can disprove prefix
agreement but cannot establish it for all 512 owners.

<details>
<summary>Check the six boundary pairs in a JavaScript console</summary>

These excerpts were transcribed from the diagnostic output. Each row
gives the run order, build, scan time, two owners and the last retired
client. Owner fields are place, admission marker, idle stamp and client
receipt, all times in ns. Places 64 and 65 match their client indices
in these captures. Compare receipts only to each other. The server
records admission after accept, so it does not time the syscall here.

```js
{
  const pairs = [
    ["forward","trace",40941438438641,[64,40940813444687,40940813917346,40940814154387],[65,40940814527549,40940814600677,40940814643691],64],
    ["forward","delay",40943404563863,[64,40942790295900,40942835532619,40942790415718],[65,40942791547932,40942791621711,40942791779260],65],
    ["forward","after",40945259649600,[64,40944662332251,40944662405339,40944662453055],[65,40944663587568,40944663640787,40944663718347],64],
    ["reverse","after",40985988362779,[64,40985375281065,40985375318450,40985375357242],[65,40985377254715,40985377393040,40985377546111],64],
    ["reverse","delay",40987937250079,[64,40987317662507,40987366081332,40987317712786],[65,40987319703416,40987319766059,40987320638935],65],
    ["reverse","trace",40989859667290,[64,40989230442969,40989230552731,40989230612304],[65,40989230690695,40989230728591,40989230771830],64]
  ]
  for (const [run, build, scan, [p,b,i,c], [q,d,j,k], retired] of pairs) {
    if (![p,b,i,c,q,d,j,k,scan,retired].every(v => Number.isSafeInteger(v) && v > 0) ||
        p !== 64 || q !== 65 || b >= d || i < b || j < d || c >= k ||
        scan - Math.max(i,j) < 100000000 || retired !== (i <= j ? p : q))
      throw Error(run + " " + build)
    console.log(run, build, {idle64MinusAdmission65: i-d, idle64MinusIdle65: i-j,
                             receipt65MinusReceipt64: k-c, retired})
  }
}
```

</details>

## Reproduce

Use Linux x86-64, Blood 0.0.19 (5e13f0cd), Lean 4.19.0 and the candidate
history including 3c170db6. Reserve CPUs 0 and 1. The [driver](capture.py)
places the client on 0 and the server on 1. Run one burst at a time.

```sh
source env.sh
m=bench.blood.one_waiter.listener.order
d=$(mktemp -d)
python -B -m "$m.build" "$d"
lean -DwarningAsError=true bench/blood/one_waiter/listener/order/Order.lean
taskset -c 0,1 python -B -m "$m.capture" "$d" > "$d/forward.jsonl" || test "$?" -eq 1
taskset -c 0,1 python -B -m "$m.capture" "$d" after delay trace plain > "$d/reverse.jsonl" || test "$?" -eq 1
```

Both capture commands returned 1 because each preserved a failed prefix.
An exit code alone cannot distinguish a deliberate inversion from another
failure. Inspect all four rows, including incomplete attempts. If the
next worker cannot run during the pause, the intended inversion may
never happen. Do not count such a run as evidence of the inversion.

## What about busy connections?

Two separate runs of the uninstrumented candidate on CPUs 0 and 1
passed the existing crowded, full and paired checks. The three-second
crowded windows with 16 clients and eight places completed 657 and 661
GETs, with 127 announced closes each. Neither window saw a lost GET or
an unannounced EOF. Both are short local repeats. The earlier crowded
loss remains unresolved.

```sh
taskset -c 0,1 python -B - "$d/plain" <<'PY'
from pathlib import Path
import sys
from bench.blood.one_waiter.capture import handover
for _ in range(2):
    print(handover(Path(sys.argv[1]).resolve(), None))
PY
```

## Capture identifiers

The summaries above come from the local measurements. The full raw rows
and automated replay are pending publication. The original JSONL SHA-256
values let another reviewer identify the exact files.

| Capture | SHA-256 |
|---|---|
| Forward | `f17d6a160ad8ce0fe68d6fbfcaf28379cb0c5aecf88708da2929f5bf3a5b74c0` |
| Reverse | `116cc80aa41f6114461bee44ace34830f326e6eddad29e5b00d80a869700987b` |
| Busy | `c70b29ea6dbf22e170bc6ff186351218fc10b843dbf7a070d5e28e6671789ae4` |
