[Blood idle admission](../blood_busy) · [#203](https://github.com/davidfowl/wirelab/issues/203) · [20 launches](summary.csv) · [Raw observations](runs.jsonl.gz)

# Did the client start its next GET in time?

In launch 5 the client started a GET **40.504 ms** after starting the previous one. The send returned at **106.209 ms**. Between those two observations the worker could have crossed the [100 ms idle floor](../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot). The connection reset at 131.199 ms.

The [Lean proof](Send.lean) rules out a retirement before the attempt if the worker honored that floor and started its idle interval after the previous GET began. It gives a possible retirement during the send interval. This ordinary build recorded neither worker activity nor request transmission. The cause remains open.

Launch 11 gives a different answer. The instrumented worker recorded its final empty receive between selection and retirement. Both samples precede the next attempt. Times below are relative to the previous GET attempt on the same connection.

| Event | Launch 5, client 3 | Launch 11, client 4 |
|---|---:|---:|
| Previous reply's Linux timestamp, ms | 0.638631–0.639262 | 0.045979–0.046771 |
| Client verified the reply, ms | 2.328229 | 0.704574 |
| Worker selected the slot, ms | Unknown | 106.590853 |
| Worker recorded retirement, ms | Unknown | 106.662500 |
| Client attempted the next GET, ms | 40.503945 | 122.932960 |
| Send returned, ms | 106.209145 | 123.108122 |
| Client saw the failure, ms | 131.198799, reset | 135.152511, EOF |

## Did the workload pass?

**No.** All 16 regular waiters got a reply. Two whole GETs failed, preventing 42 subsequent attempts. Both losses occurred with client and server sharing a CPU. Each row covers four launches and 1,312 planned incumbent exchanges. CPU time and peak resident memory are per-launch medians, with [the same accounting as #195](../blood_busy#cost-and-variability).

| Listener and writes | Replies | Failed | Never attempted | Server CPU ms | Client CPU ms | Peak KiB |
|---|---:|---:|---:|---:|---:|---:|
| Ordinary, whole | 1,285 | 1 | 26 | 46.22 | 108.83 | 2,298 |
| Logged, whole | 1,295 | 1 | 16 | 72.54 | 171.42 | 2,394 |
| Ordinary, split | 1,312 | 0 | 0 | 67.00 | 131.27 | 2,400 |
| Logged, split | 1,312 | 0 | 0 | 82.93 | 162.96 | 2,492 |

Split writes carry the first byte of the next GET. They keep work in progress and can extend waiter latency. The one-second limit for silent incumbents is a separate test. The original [three losses](../blood_busy) stay on record.

## Which clock are we measuring?

[The driver](run.py) repeats #195 with the [Linux reader](../receive_stamps/stamps.py) from the .NET experiments. It captures the software timestamp attached to the last nonempty read of each validated response. Clock samples bracket each launch. The largest interval width over 6,437 incumbent replies was 1,171 ns, assuming a constant realtime-to-monotonic offset. That bounds the conversion error only.

Four extra launches requested 450 ms pauses. In launch 17 the delay followed verification and the worker retired during the pause. In launch 19 the client deferred reading follow-up 1. The worker retired during that delay, **48–49 µs before the recorded timestamp**. TCP can combine segments. A later segment could account for the stamp. We cannot infer exactly when the response data reached the client. Both split controls completed all 328 replies.

[Replay](report.py) matches peer port and request ordinal within a launch. It rejects a stamp entirely before worker input. A later worker read prevents attributing a retirement to the preceding gap. The [interval proof](../receipt_order/Order.lean) applies to the final receive between the logged selection and retirement. It leaves overlapping intervals unresolved. The [gap proof](../receive_stamps/Receive.lean) separates time before the stamp, time to verification and time to the next attempt. Neither proof verifies the observer, Linux or the native code.

## Reproduce

The [capture revision](https://github.com/davidfowl/wirelab/commit/d966b33271b17305095241beb7f087b4e0001735) used CPUs 2 and 4 with a shared four-CPU quota. Both binary hashes match #195. Reviewer `observer_review` independently replayed all 20 launches from that revision and checked the three logged loss intervals with Lean. The replay checks observations. Only a live run verifies the bytes.

```sh
source env.sh
pkg=tests.server.admission.blood_receipt
python -m "$pkg.report" --prove
python -m unittest "$pkg.test_report"
dir=tests/server/admission
work=$(mktemp -d)
lean -o "$work/Timing.olean" "$dir/blood_busy/Timing.lean"
LEAN_PATH="$work" lean "$dir/blood_receipt/Send.lean"
# Expected nonzero exit on the saved workload.
python -m "$pkg.report" --require-progress
```

For a fresh capture use Linux x86-64, two available CPUs and a new output path. This host denied network namespace creation, so we used the driver's exclusive port lock on 18198 and omitted the launcher.

```sh
(cd examples/blood && blood build -o hello)
out=$(mktemp -d)/runs.jsonl.gz
python tools/netns.py python -m "$pkg.run" "$out" --cpus 2 4 --revision "$(git rev-parse HEAD)"
python -m "$pkg.report" "$out" --prove --require-progress
```
