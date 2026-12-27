# Can Blood reuse the 64 KiB response allocation?

## Expectation before measuring

The [boundary store](../../../../../comparison/boundary/blood/main.blood)
copies the selected value into a new response on each GET. Retain the
copy and the mutex scope. Try reusing just the empty byte array after the
response has finished. A per-visit array may help pipelined requests.
A client waiting for each response can park after each GET, leaving that
array behind. A worker can keep one empty array across clients without
retaining one per parked connection. At eight workers, allow at most
512 KiB of array capacity between jobs.

Expect the worker version to carry 64 KiB across connections, the visit
version to carry it only through pipelined calls and neither to retain
a larger allocation. Require the same body, length and order across PUT,
GET, HEAD, missing keys and shorter replacements (RFC 9112 §§6.3 and
9.3.2). Compare fresh, visit and worker on the identical native binary.
Expect a CPU saving at 64 KiB and little effect at 3 B. Keep the
[scale comparison band](../../../../scale/#what-this-does-not-show).
A result within about 10% is inconclusive. These are short experiments,
with no change to deployed code, CPU targets, response limits or TCP.

## Scope and controls

[Build](build.py) extracts the boundary store and wire library from
[the measured revision](https://github.com/davidfowl/wirelab/tree/f75084b4bd7f6e31f87d4142589ff4f4a9b0b627)
into a temporary workspace. It adds a mode argument
to the store, a diagnostic endpoint and a spare byte array on the
private Visit in this copy. One binary runs all three modes. Fresh mode
still pays for the extra fields, mode tests and diagnostic path check.
It is a control inside the experiment.

The response starts with an empty body. Visit and worker modes move
the spare into it when constructing a Response. Only after the existing
write completion and outcome settlement may a body with capacity at
most 65,536 move back. Clearing resets the logical length. It does not
scrub storage. The worker design moves the spare between a local in
each [worker](../../../../../src/blood/shutdown.blood) and the current
visit. The parked guest never holds a spare. No new shared queue, lock
or thread. [Lean](Reuse.lean) bounds the retained capacity after
successful writes assuming one exclusive allocation per worker and
unchanged capacity on transfer. This excludes live replies, allocation
overhead and the store. It does not prove the Blood compiler's moves.

The [socket check](check.py) uses one worker to make the successor
connection deterministic. In addition to verifying the original bytes,
HEAD metadata, a missing key and a shorter replacement, it reads capacity
at callback entry. Each check opens a new server. A short pipeline in a
single send is expected to reach one worker visit on loopback. TCP does
not guarantee that grouping.

| Mode | Within pipeline | Next connection | After 65,537 bytes |
|---|---:|---:|---:|
| Fresh | 0 | 0 | 0 |
| Visit | 65,536 | 0 | 0 |
| Worker | 65,536 | 65,536 | 0 |

These are [measured capacities](capacity.txt) in bytes. An offline
test compares these rows with the executable Lean predictions. They establish the availability of space
before appending a reply, without identifying allocation addresses.
Removing the clear operation passed fresh mode and failed on the
second 64 KiB GET in visit mode. It declared 131,072 bytes. The final
capacity reply now requires EOF, after reviewer `shutdown_review`
noticed that trailing data there could pass at f75084b4. The reviewer
independently rebuilt both executables at that revision, matched both
hashes and probe rows, caught the stale operation in visit and worker
modes, then reran all three modes with the EOF check.

## Measured cost

**Keep fresh responses.** The worker version made capacity available
at the next callback. We cannot show that it saved CPU on the scale
workload. It also allows a callback to retain capacity across unrelated
connections. A real design would need a policy for arbitrary handlers,
including those that replace the body or transfer a request buffer.
This store never uses those features. The pressure and cancellation
checks for [shared replies](../snapshot/PRESSURE.md) concern a different
design.

[Raw samples](trials.jsonl) at f75084b4. Six trials per case and mode,
all six mode orders. Each cell used a fresh process with eight workers
and 512 places. The [existing checked driver](../../build.py) sent
four GETs at a time, waiting for each reply before reusing its connection.
It warmed up with 5,000 or 20,000 GETs and checked 20,000 or 40,000 more
for 64 KiB or 3 B respectively. All 1,080,000 measured replies passed.
Medians across processes follow.

| Body | Mode | Server µs/GET | Driver µs/GET | Server runnable wait µs/GET | p50 µs | p99 µs | Warm / end PSS KiB |
|---|---|---:|---:|---:|---:|---:|---:|
| 64 KiB | Fresh | 66.99 | 53.30 | 338.74 | 125 | 5,640 | 2,559 / 2,561 |
| 64 KiB | Visit | 89.79 | 88.76 | 448.45 | 136 | 8,915 | 2,564 / 2,569 |
| 64 KiB | Worker | 54.91 | 56.79 | 237.95 | 108 | 6,562 | 2,564 / 2,565 |
| 3 B | Fresh | 23.67 | 27.03 | 65.16 | 43 | 2,704 | 1,977 / 1,976 |
| 3 B | Visit | 27.53 | 36.38 | 73.32 | 47 | 3,515 | 1,976 / 1,979 |
| 3 B | Worker | 24.59 | 29.11 | 62.88 | 46 | 3,310 | 1,985 / 1,983 |

Comparing the separate medians would suggest a benefit at 64 KiB.
Pair by trial instead. Worker CPU divided by fresh was 0.531, 1.531,
1.433, 0.560, 0.890 and 5.195. The median was **1.161**. All trials
remain in the report, including large reversals. At 3 B the paired
median was 0.958. Visit medians were 1.298 and 1.312 respectively.
Other builds and runtime launches used this host, including CPU 1
during measurements. CPU 1 hosted the server and CPU 4 the Go driver.
Time waiting to run exceeded actual server CPU for every median.
Keep the [historical CPU target](../../../../scale/targets/) open.

[Runner](run.py) samples the driver process clock at its ready and done
markers. The [server clocks](../../clocks.py) start inside that interval
and include all server threads. PSS is sampled after warmup and at the
end. It cannot count allocations or bound runtime peaks. No tracing
counted actual reuse in timed exchanges. The [earlier pinned nginx
comparison](../../#follow-up-experiment) sends files. Its sendfile
path motivated avoiding redundant copies, but this trial preserves the
store copy. No production reference was rerun.

## Reproduce

From the repository root on Linux with Blood 0.0.19 and Go 1.27.5.
The build and source test use Git and tar. A shallow checkout needs
the measured commit locally. Fetch it if missing.

```sh
git cat-file -e f75084b4bd7f6e31f87d4142589ff4f4a9b0b627^{commit} ||
  git fetch origin f75084b4bd7f6e31f87d4142589ff4f4a9b0b627
```

Port 18126 must be free. This host denied unshare, so measurements
used the exclusive loopback fallback with the existing port lock.
The replay and proof need no server.

```sh
source env.sh
m=bench.blood.profile.copy.reuse
python -B -m unittest "$m.test_reuse"
python -B -m "$m.report"
lean -DwarningAsError=true bench/blood/profile/copy/reuse/Reuse.lean

work=$(mktemp -d)
python -B -m "$m.build" "$work/store"
python -B -m bench.blood.profile.build "$work/load"
python tools/netns.py python -B -m "$m.check" "$work/store" > "$work/probes"
diff -u bench/blood/profile/copy/reuse/capacity.txt "$work/probes"
python tools/netns.py taskset -c 4 python -B -m "$m.run" "$work/store" "$work/load" > "$work/trials.jsonl"
python -B -m "$m.report" "$work/trials.jsonl"

python -B -m "$m.build" "$work/stale" --stale
# Expected failure on the second GET with Content-Length 131072.
python tools/netns.py python -B -m "$m.check" "$work/stale"
```

The first line of the capture records both binary hashes. The generated
source digest was `cdd17157ea7489a22bf22b51434d6ee2d312464cd516cf85a0d312b94a83d20d`.
The deliberately changed binary was
`318e437f3efd018bab38fb63bdca8322a9e37359be2eaf2d1d2f0f744ef0591e`.
Replay rejects missing or reordered trials and invalid clock brackets.
It accepts a plausible changed client CPU count, so it cannot establish
the provenance of a file.

## Replay after the listener changed

The listener changes in [4cb5e4b4](https://github.com/davidfowl/wirelab/commit/4cb5e4b4)
moved the worker call that the experiment edits. Applying the edit to
the latest checkout stopped in shutdown.blood before a probe could run.
The builder and regression now start at f75084b4. The test checks the
generated source digest above before comparing the two variants.

On Linux x64 with Blood 0.0.19 and Debian Clang and LLD 19.1.7, two
clean builds agreed byte for byte. They produced a different executable
from the archived run despite matching its source digest. The reason
remains open. These are the repeat's SHA-256 values.

| Build | Repeat |
|---|---|
| Store | `979d1274d702d6a4f79149903cee8ef573b592bc4144218b926c1fc1b42ec14c` |
| Omitted clear | `ebe2fbbbd873b2ef7571dc25efb0e6224ebcc00872582d45c03c1dcde22fe6b8` |

The repeat matched all three capacity rows in an isolated loopback
namespace. The altered binary passed fresh mode. Both visit and worker
modes declared 131,072 bytes on the second GET and failed as expected.
This checks the historical experiment only. The timings above belong
to the original binaries. The current listener needs a separate design
and measurements before adopting any response reuse.
