# Does the combined watcher pass in a complete Blood workspace?

**Keep the shipping listener unchanged.** The full-workspace example
missed four first-reply deadlines in two eight-place bursts. A third
burst on the same executable met all eight. Keep both original failures
and the repeat.

[The earlier candidate](../) used a private selector in a two-member
workspace. Remove that selector, keep exactly the predicate selected
by mode 2 and use the complete workspace. Keep the [local rule](../../../../../../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
and every earlier check. At eight places, admit eight new clients in
less than one second each. At the default limit retire exactly one
idle incumbent for one arrival, 65 for 65, in the expected oldest set.
Check another complete GET on every survivor and newcomer. An announced
close also fails these burst checks. RFC 9112 §9.5 permits asynchronous
idle closure. The deadline and reuse requirements are ours.

[An earlier listener wake](wakeup/) reduced the first wait. In a
[matched comparison with pinned nginx](wakeup/known/#how-strict-is-the-target)
the revised watcher answered every reuse attempt. One fresh request
remained pending. Its separate deadline and idle-close misses stand.

## Where did the time go?

Each client starts its own clock before connecting and stops after
verifying the entire response. Times below are ms for the 8/8 burst.
The last send is relative to the driver's burst start. Server CPU
covers pressure through the last receipt. Driver CPU includes setup,
checking the original owners and the successor GETs.

| Run | Build | Last send | Worst receipt from own start | Late | Server CPU | Driver CPU | Settled PSS KiB |
|---|---|---:|---:|---:|---:|---:|---:|
| First | Wait only | 68.540 | 1,468.445 | 3 | 13.056 | 102.609 | 1,858 |
| First | Combined | 1.118 | 1,380.674 | 3 | 21.290 | 95.790 | 1,869 |
| Reverse | Combined | 0.564 | 1,009.623 | 1 | 9.448 | 16.380 | 1,847 |
| Reverse | Wait only | 0.508 | 1,602.722 | 4 | 48.387 | 37.938 | 1,839 |
| Retry | Wait only | 1.181 | 1,109.645 | 1 | 7.518 | 21.629 | 1,887 |
| Retry | Combined | 1.337 | 808.337 | 0 | 10.141 | 21.395 | 1,915 |

[First](first.jsonl) overlapped native builds. Reviewer `root` ran
[reverse order](repeat.jsonl) independently on the same binaries.
All measurements used CPU 0 for clients and CPU 1 for the listener.
The [retry](isolated.jsonl) had lower compiler contention and no
concurrent Blood build. All three shared a host and CPU quota.
The timing lock serializes cooperating measurements. Comparing the
two builds also changes the workspace and compiled code layout.
The measurements cannot attribute the misses to any one of those
changes or to the host.

The first combined run verified replies six through eight at
1,080.480, 1,128.595 and 1,381.761 ms from the common start.
The last request's own interval was 1,380.674 ms. The client's last send had already completed by 1.118 ms. Receipt
spacing includes driver scheduling. Neither CPU clock tells us when
a vacancy existed or when a waiting worker ran.

**Next check.** Repeat 8/8 on the same build beside an instrumented
copy. Record the scheduled watch wake, actual first scan, confirmation,
last readiness poll, vacancy and successful accept on each turn.
Join the accepted slot and stamp to the [first worker clock](../../../)
and time the final client read separately. A late watch wake and a
prompt scan finding no eligible owner need different remedies. Keep
the original end-to-end deadline even if the delay comes after accept.
[Earlier rank traces](../trace.jsonl) and [#291's partial-head checks](https://github.com/davidfowl/wirelab/issues/291#issuecomment-8117707311)
use other builds. This trial includes #291's added native test source
at fa36f32f. Its unshipped line-reader experiments were absent.

## What else passed or failed?

* At 512/1 both first warmups aborted before pressure with an ended
  incumbent. The entire aborted trials took 11.246 and 12.719 s.
  We cannot date the first close or infer its cause. No server
  CPU or burst replies were available for those trials. In both
  later runs the combined watcher closed one and the earlier build
  closed 64. In reverse the latter skipped index 63 and closed 64,
  failing the original closed-set check too.
* At 512/65 the candidate closed 65 and the earlier build 128 in
  every run. Combined worst reply times were 230.085, 249.639 and
  239.799 ms. Each of the 16/3 whole, partial and silent cases met
  the deadline and checked 16 successors in all three runs.
* Both builds answered the delayed 850 ms reuse with an announced
  final reply each time. All [26 existing controls](controls.jsonl)
  passed on the candidate. In two sets of 2,048 replies there were
  no lost requests or silent EOFs. Admission p99 / maximum were
  699.22 / 756.05 ms over 301 admissions and 660.39 / 695.45 ms over
  322. With eight active partial heads the separate progress test
  took 1,788.196 and 1,807.513 ms. It requires overlap and completion
  and has no one-second idle-owner requirement.

[Replay](replay.py) retains 12 failed rows, including two failed
setups. [Controls](test_qualification.py) change the binary,
remove a successor, invent a clock on an aborted run and require
all three series. The native helper [matched Lean](boundary.py)
on 47 samples. Making the 400 ms endpoint inclusive changed two
answers. Removing the extra wait changed nine. The unchanged
[time](../../Delayed.tla) and [vacancy](../../../../watch/batch/departures/Admission.tla)
models were checked separately in the earlier comparison. They
give no bound on scheduling under contention.

The native example, adapter, store, client and handover host built.
Lint reported unused capabilities. The qualification stopped before
the complete portable and cross-language listener runs, live mutation
suite and sustained comparisons. Existing [release dependencies](../../../../../../../../../docs/READINESS.md#production-exit-criteria)
remain open. No production sources or release criteria change here.

## Reproduce

Linux x86-64, Blood 0.0.19, Lean 4.19 and Python 3.12. The [recipe](production.py)
requires the exact watcher `155806d0` and checks the entire result
`4d0ecac7`. Checked executables were `ed61d986` for the full workspace
and `81a2e8ee` for the earlier wait-only comparison. The replay checks
the recorded digests. Reviewer `root` independently
reproduced the seven tests, twelve failed rows, native boundary
checks and both mutations at 3d93497a, and matched the reverse file
byte for byte. These checks cannot authenticate a forged log.

```bash
source env.sh
base=tests.server.admission.handover.window.first_accept.retire
m=$base.refill.qualification
python -B -m unittest "$m.test_qualification"
python -B -m "$m.boundary"
python -B -m "$m.replay"
```

Replay exits 1 on the retained failures. For a bounded live repeat
save every output even when a comparison returns 1. Network namespaces
were denied here. We omitted `python tools/netns.py` and used exclusive
ephemeral loopback. Run the lower-contention retry separately once
other builds have subsided.

```bash
work=$(mktemp -d)
mkdir -p "$work/tree" "$work/db" "$work/joint/examples/blood" ../scratch/wire
git archive fa36f32f | tar -xC "$work/tree"
python -B -m "$m.production" "$work/tree"
(cd "$work/tree/examples/blood" && blood --db "$work/db" check &&
    blood --db "$work/db" lint && blood --db "$work/db" build -o hello)
ln -s "$work/tree/examples/blood/hello" "$work/joint/examples/blood/probe"
python -B -m "$base.build" "$work/plain" --plain
sha256sum "$work"/{plain,joint}/examples/blood/probe
run_qualification() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py \
        python -B -u -m "$base.refill.capture" "$work" "$@"
}
run_qualification >"$work/first.jsonl"
run_qualification --reverse >"$work/repeat.jsonl"
run_qualification --controls >"$work/controls.jsonl"
run_qualification >"$work/isolated.jsonl"
python -B -m "$m.replay" "$work"
```

[What happens if the watcher sleeps using an old clock?](poll/)
