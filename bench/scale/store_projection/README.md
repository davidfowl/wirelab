# Can the store keep one field and serve the same requests?

**Yes for the requests we tried. The CPU saving remains uncertain.**
The store can ask for its one field and keep its observed behavior.
Selecting fewer fields reduced allocations in the earlier [allocation experiment](../kestrel/fields/).
Here, with 50 fields, median server CPU fell from 149.78 to 110.91 µs
per verified GET. Yet the two unchanged stores in round two took
150.3 and 57.3 µs. That variation alone exceeds the median difference.
Keep the original comparison store and the [CPU question](https://github.com/davidfowl/wirelab/issues/295)
open. A useful follow-up would compare a later window of each of these
same processes against its first window before changing another API.

## What held across repeats?

For each workload, each row gives medians of ten fresh processes.
Time is in µs per verified GET. Wait is summed runnable delay on
matched threads. PSS is the sampled server peak in KiB. Full
[records](trials.jsonl.gz) and [replay](report.py) include p50,
reconnections and both ends of each memory trace.

| Reply / fields | Store | Server CPU | Server wait | Client CPU | Client wait | p99 | GET/s | PSS |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 3 B / 1 | C# full | 63.08 | 47.28 | 25.15 | 60.49 | 2,257 | 16,187 | 44,876 |
| | C# selected | 57.82 | 42.58 | 23.67 | 57.73 | 2,248 | 18,347 | 44,762 |
| | nginx | 19.06 | 5.11 | 21.07 | 19.50 | 477 | 38,056 | 2,871 |
| 3 B / 50 | C# full | 149.78 | 74.07 | 25.89 | 110.73 | 3,913 | 9,521 | 69,657 |
| | C# selected | 110.91 | 66.07 | 25.34 | 89.76 | 3,467 | 12,128 | 63,351 |
| | nginx | 24.37 | 3.36 | 24.11 | 24.64 | 613 | 32,120 | 2,866 |
| 64 KiB / 1 | C# full | 119.86 | 71.18 | 52.76 | 107.65 | 4,718 | 8,314 | 44,624 |
| | C# selected | 87.68 | 65.89 | 42.64 | 86.58 | 2,640 | 11,273 | 44,339 |
| | nginx | 26.40 | 8.47 | 36.54 | 36.70 | 1,349 | 24,949 | 2,869 |

The [existing rule](../kestrel/dated/report.py) requires the slower
candidate to beat the faster baseline by at least 10% and more than
the baseline pair's spread in **every** round. Field selection cleared
that bar in 0, 1 and 0 of five rounds respectively. The reverse cleared
none. nginx beat the full store in 4, 3 and 5 rounds and the selective
store in 4, 4 and 2. Only the 64 KiB comparison with the full store
cleared all five. The same results would be misleading as a ranking
of HTTP parsers. Client scheduling, response delivery and connection
turnover all differ.

## Expected behavior before timing

The [C# comparison store](../../../comparison/boundary/csharp/Program.cs)
uses exactly one initial field. On an existing key, keep its literal
If-None-Match wildcard test for GET and HEAD (RFC 9110 §13.1.2).
Preserve a missing key, ordinary and conditional replies, all checked
payload bytes, response framing, PUT trailers and successors on the
same socket. This fixture has no general entity-tag evaluator. Keep
application data independently owned and all parser checks enabled.

Compare a disposable copy selecting only that name with the unchanged
store using the same .NET 11 library. A deliberately wrong selection
should still pass an ordinary GET, then fail both conditional methods.
Supplying the neighbor alone should still return 200 because the
handler checks the name too.
Keep the existing server GC configuration and runtime tiering defaults.

Measure 3-byte and 64 KiB GETs, plus the small reply with 50 fields,
on four open sockets. Repeat both stores and pinned one-worker nginx
in five shuffled rounds. Measure server CPU per verified reply, driver
CPU and scheduler wait separately, PSS, latency and reconnects. Use
the existing 10% CPU threshold beyond the control spread in every round.
Keep the original 20,000/40,000 and 5,000/20,000 warm/measured counts.
A change confined to the comparison store cannot establish a faster
HTTP library. This comparison neither changes startup nor settles the
full scale matrix.

## What does the handler have to remember?

It only needs the answer to one question about the initial fields.
Does any normalized field have the name `if-none-match` and the
literal value `*`? In [the private copy](build.py), the handler requests
that field through `ListenProjectedAsync` and searches SelectedHeaders.
The library, key lookup, PUT body copy and trailer inspection stay the
same. As in the [field experiments](../kestrel/fields/), the parser
must check even the fields that the application discards.

The [wire checks](control.py) put another GET on the same connection
after each GET or HEAD. That makes an extra body after a 304 visible.
Both correct builds passed. A deliberately wrong selection also passed
the plain requests, PUT replacement, trailer and Link checks. It
returned 200 in all six cases that required 304. Even a wildcard on
the neighboring name returned 200. Our first prediction of 304 there
was wrong because the application checks the name a second time.

[Lean](Selection.lean) proves that filtering to the target name preserves
the predicate over every list of already classified fields and that
the neighboring filter always loses a match. We assume correct parsing,
case normalization, whitespace handling and field classification.
The two missing-key 404s per row are fixture expectations. Running the
model produces [the six status sequences](controls.txt) for an existing
key with no extra field, wildcard, mixed-case wildcard with whitespace,
other tag, neighbor alone, 49 unrelated fields, then those fields plus
a wildcard. The final two columns exercise an absent key first without
and then with a wildcard. Each successor returned the stored
three bytes. Codex shutdown_review rebuilt at 339e87cd and reproduced
the extended b65d4bce checks and all 54 statuses independently.
The assembly hashes differed across builds. Both Go driver hashes agreed.
No compiler, socket or general conditional-request proof follows.

## How to read the timings

The [driver](../main.go) never sends a conditional during timing.
The small and large requests have Host alone. The wide request adds
49 unrelated names to Host. The wide conditional **control** adds one
more, making 51. Each fresh process receives a PUT before warmup. Each
GET checks status, length and all body bytes. We measured 3,000,000 GETs
across 90 processes, with another 1,350,000 during warmup. A pair of
processes per mode and workload runs in each round in [seeded order](run.py).

We use the [same clock boundaries](../copy_path/#how-the-samples-were-taken).
GET latency excludes redial. Wall time includes it. Process CPU includes
reporting. Runnable wait sums covered threads only and may exceed elapsed
time. PSS sampled about every 25 ms can miss a peak and does not measure
allocated bytes. The C# store holds arrays in memory, allows 28 slots
and retires connections after 100 requests. The pinned one-worker
nginx DAV store uses files, sendfile and a 1,000-request limit.
[Lean replacement bounds](../copy_path/Replacement.lean) allow the
initial and final partial quotas of four sockets. A wrong count within
the bounds can pass. Different stores, closure rates and host contention
limit attribution. This is a comparison of complete paths, with no
change to concurrency policy.

## Reproduce

Run offline replay with Lean 4.19.0. The native comparison used Linux
x86-64, SDK 11.0.101, runtime 11.0.1, Go 1.27.5 and
[nginx 1.31.12 at 52f869bc](../../../comparison/boundary/build-nginx.sh).
The capture rejects a different nginx binary digest, even if a different
compiler produces it from the same revision. We reused the binary from
[the sendfile comparison](../copy_path/). The store sources are pinned
at 5dd2285d. No runtime tiering or processor-count override was set.

```bash
source env.sh
m=bench.scale.store_projection
python -B -m unittest "$m.test_report" bench.scale.copy_path.test_report
python -B -m "$m.report"
```

For a fresh finite capture use a new directory with room for the Go
build cache. The host denied network namespaces, so we reserved loopback
ports 18124 and 18125 with the shared timing lock instead. The processes
shared CPUs 0 and 1. Other compilation and host activity were possible.

```bash
unset DOTNET_PROCESSOR_COUNT
job=$(mktemp -d)
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$job/nginx"
python -B -m "$m.build" "$job/out"
python tools/netns.py taskset -c 0,1 python -B -m "$m.control" "$job/out"
for i in 1 2 3 4 5; do
    python tools/netns.py taskset -c 0,1 python -B -u -m "$m.run" \
        "$job/out" "$job/nginx/objs/nginx" "$i" > "$job/round$i" || exit 1
done
cat "$job"/round{1..5} > "$job/results.jsonl"
python -B -m "$m.report" "$job/results.jsonl"
```

The first Go build ran out of disk space. We rebuilt both drivers
before capture. The [driver tests](../copy_path/driver_test.go) also
needed a fresh RAM-backed compiler cache after a disk error. Both
generated drivers passed three repeats of the correct payload, changed
last byte and wrong length cases. Run the following in the same shell.

```bash
for mode in normal wide; do
    cp bench/scale/copy_path/driver_test.go "$job/out/$mode/"
    (cd "$job/out/$mode" && go test -trimpath -count=3 main.go driver_test.go)
done
```

The archived statuses and measurements cannot establish that an
unrecorded workload ran or recover individual responses. Replay checks
the pinned nginx identity and consistency of every binary digest across
the series. A consistent substitution of the other digests could pass.
Independent wire reproduction covers behavior. The CPU observations
come from one shared host.
