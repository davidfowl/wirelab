# Blood refill after uploads and replies can park

**Do not ship this candidate.** The same ordinary Blood executable missed
the one-second admission target once and lost two reused requests.
[Issue #303](https://github.com/davidfowl/wirelab/issues/303) stays open.

## What changed since the first qualification?

RFC 9112 §9.5 permits an asynchronous close. Our [local policy](../../../../../../../../../spec/CONNECTIONS.md)
requires a complete reply in under one second on the silent-owner admission
test and no lost requests in the crowded and repeated reuse tests.
Keep the oldest choice, two scans, last readiness check and all original
thresholds. Before the run we also required that no partial head, parked
body, waiting reply or closing connection supply a vacancy.

The [disposable watcher](../../build.py) tries one accept after each forced
retirement. It rechecks demand and capacity before trying again. The
600 ms guard protects a peer already idle at handover. A turn still has at
most 64 attempts. After #291 an upload and a waiting reply share a
reservation. Both use an infinite idle stamp. The trial additionally
requires an absent reservation in both selection and counting. This
keeps even a stale finite stamp from retiring a parked body. The
shipping watcher is unchanged.

We built the ordinary public example in the full Blood workspace from
[4aec035c](https://github.com/davidfowl/wirelab/tree/4aec035c)
with only this watcher replaced. The preimage SHA-256 starts with
`832911d3`. The updated [preimage and forward checks](../../../test_watch.py)
pin both files in ordinary and disposable checks and preserve the previous final
poll check. The generated watcher matched the trial source byte for byte
(`0eaca9e9a981e6951744f4f8e7c07dcb90c50ab6d92db63c71dc97b90d1545a4`).
Blood 0.0.19 on Linux x86-64 built example
`22a61440c213e9d588fc01581c96db15b7609224a99d625d707a082b8e2cdddf`.
Lint reported unused capabilities in the workspace.

## Where did the candidate fail?

* **[First burst series](bursts-aborted.jsonl).** With 16 places and three
  new clients, all three sends returned within 0.317 ms. Two clients
  verified replies by 130 ms. The third took **2,731.44 ms**. Total
  server CPU across the burst was 312.47 ms. Exactly three originals
  closed and 16 clients reused their connections. A later run with 512
  owners stopped before pressure with `incumbent ended before pressure`.
  Five complete rows precede that abort. Warmup with 128 owners already
  took 4.33 seconds. We have no idle timestamp for the first peer to
  leave the 512 case.
* **[Eight places](wide-controls.jsonl).** Crowded and cost each lost
  one reused request in the second block. No fresh request was lost.
  The 350 ms return in that block also failed the schedule check. The
  returning client attempted its GET 124.64 ms late and got its reply
  before the waiter recorded its send completion. Both replies arrived,
  but we cannot credit the intended overlap.
* **[Repeated bursts](bursts.jsonl).** Each of 242 arrivals displaced one
  original across 13 fresh processes. All survivors and arrivals replied
  again. The worst reply took 275.39 ms at 16 places and three arrivals,
  the same case that missed the target earlier.

| Eight-slot case | Reuse losses | Server CPU, ms | Client CPU, ms | Elapsed, ms | Peak RSS, KiB |
|---|---:|---:|---:|---:|---:|
| Crowded 1 | 0 | 357 | 914 | 3,329 | 2,572 |
| Crowded 2 | 1 | 337 | 992 | 3,405 | 2,572 |
| Cost 1 | 0 | 2,126 | 3,947 | 12,162 | 2,584 |
| Cost 2 | 1 | 1,637 | 3,516 | 11,856 | 2,576 |

The first series shared CPUs with compilers. We coordinated the next
two captures on CPUs 0 and 1, still sharing a host quota with other
processes. The ordinary example emits no server-side close times.
Client send completion cannot establish when a server read arrived,
and total CPU cannot locate a scheduling gap. Keep the two losses
separate from the observed late wake in another schedule. The next
[diagnostic](trace/) paired real server polls with client attempts.
Its controls distinguish two kinds of missed return. The fresh
workloads saw no forced retirement and cannot explain these losses.

A later [turn timing experiment](cadence/) reduced the wait
for eight simultaneous arrivals but stopped on an announced close
in an independent run. It also remains outside the shipping path.

## What still holds?

The [public runs](public.txt) reused all 511 idle connections three
times when one place was free. The default saturation and partial-head
checks passed. Allowing 513 places still exposed a missing retirement.
The unchanged eight-place idle control passed. Its 10 ms variant hit
the wrong check. The client spent 1.350 seconds connecting and 1.723
seconds overall. We cannot credit early-close detection. The script
stopped there, leaving six changes untested in this trial. We stopped
production integration without a complete cross-language gate.

The [native fixture](../../departures/boundary.py) matched Lean on 75
clock triples and 201 budget counts. Removing either reservation check
selected or counted a synthetic parked guest with a finite timestamp.
It models the reservation by presence alone. The [bounded TLC model](../../departures/Admission.tla)
checked 146 states and retained the stale and batch counterexamples.
Neither result proves wall-clock progress or absence of socket races.

## Reproduce

Run from the repository root after sourcing `env.sh`. The replay
**must exit 1** on the saved evidence, reporting five failures including
the interrupted series. The unit tests require those results.

```sh
m=tests.server.admission.handover.window.watch
q=$m.batch.qualification
python -B -m "$m.batch.departures.boundary"
python -B -m unittest "$m.test_watch" "$q.test_controls" "$q.parked.test_parked"
python -B -m "$q.parked.check"
```

For a fresh bounded run, keep the workspace members and all original
limits. Use a new directory and preserve interrupted files. The host
denied `unshare` so the recorded runs used private loopback, ephemeral
ports and a shared timing lock. Coordinate fixed ports separately for
the [public adapter checks](../).

```sh
w=$(mktemp -d)
python -B -m "$q.build" "$w/wide" --only-example
cp "$w/wide/examples/blood/hello" "$w/wide/examples/blood/probe"
mkdir -p ../scratch/wire
measure_refill() {
  flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -m "$@"
}
measure_refill "$m.batch.controls" "$w" --wide >"$w/wide-controls.jsonl" || echo 'Keep every failed control'
measure_refill "$q.parked.check" "$w" --capture "$w/wide/examples/blood/hello"
```

Reviewer `root` independently extracted a clean archive of
[4676a89f](https://github.com/davidfowl/wirelab/tree/4676a89f), rebuilt
the native fixture and reproduced the 75 triples and 201 budgets.
Ten Python tests passed. The reviewer also reproduced the five replay
failures and exit status 1. This confirms the archived evidence. The
reviewer did not repeat the live timing failures.
