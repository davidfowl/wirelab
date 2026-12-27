# Which C# API should a header-selective GET use?

## Expected behavior before timing

For GET /stored-body on this fixture only, return a three-byte body
selected by the initial X-Field-24 lines. Field names compare without
case (RFC 9110 §5.1). Keep every occurrence in order (§5.3) and keep
case in the values (§5.5). A missing field, one value and two ordered
values select different arrays. Other fields may be omitted from the
handler view. The parser still checks all fields. Keep Host, response
framing (RFC 9112 §6.3), Date, body and same-socket persistence through
the announced close. Do not pool objects retained by an application.

Compare the default listener, projection alone, the same projection
on a registered endpoint, and a synchronous borrowed endpoint on
the same routes. Compare terminal Kestrel in the same host. Run five
rotations of both copies of all five modes for the short and 50-field
requests. For each step require at least 10% lower server CPU than the
faster control, beyond the duplicate control spread, in all five rounds
to call a CPU improvement. Report allocation separately and preserve
the small case, p99, client scheduling and identical-build reversals.

## Recommendation

**Select only the fields the handler needs.** With 50 fields, selecting
one cut median managed allocation on the socket workload from 5,257 to
574 bytes per GET. This API lets an asynchronous handler keep its request.
For synchronous work a borrowed endpoint saved another 84 bytes against
the matching buffered endpoint by paired median. No comparison met the
five-round CPU criterion. Keep the listener defaults.

The choice depends on what the application observes. This fixture reads
only the method, target, authority and one named initial field. A handler
using arbitrary names needs the full view. Borrowed views end when the
callback returns. Copy a field to keep it. These results do not cover
streaming or transfer ownership of any pooled storage to an application.

## Socket results

[Five shuffled rounds](trials.jsonl), with two fresh copies per mode
in each round. Each cell is a median of ten process summaries. CPU and
allocation are per GET. Client CPU includes validation. Start measures
time from batch submission to the last of the four senders starting.
The p99 includes client observation. Both timings are milliseconds.

| Shape | API | Server µs | Managed B | GET/s | p99 | Client µs | Start |
|---|---|---:|---:|---:|---:|---:|---:|
| Short | Full | 62.15 | 550 | 9,330 | 4.18 | 63.91 | 2.21 |
| | Projected | 50.20 | 497 | 12,499 | 2.55 | 61.79 | 2.59 |
| | Buffered route | 61.88 | 503 | 9,672 | 4.20 | 66.09 | 3.94 |
| | Borrowed route | 59.87 | 415 | 11,609 | 2.87 | 57.88 | 1.84 |
| | Terminal Kestrel | 98.11 | 179 | 8,328 | 4.60 | 72.50 | 1.35 |
| 50 fields | Full | 67.38 | 5,257 | 10,038 | 4.33 | 50.00 | 4.02 |
| | Projected | 50.84 | 574 | 10,503 | 3.55 | 52.63 | 5.21 |
| | Buffered route | 48.71 | 571 | 13,266 | 2.64 | 46.08 | 3.48 |
| | Borrowed route | 55.69 | 483 | 11,303 | 3.43 | 43.20 | 3.66 |
| | Terminal Kestrel | 105.43 | 4,170 | 8,003 | 2.93 | 55.47 | 2.47 |

The [paired report](report.py) compares the same launch labels within
a round. Do not divide the table medians to recover its ratios. For
example, projected versus full small GET CPU **rose 12.12%** by paired
median, despite a lower standalone median. Only one round cleared the
CPU rule there and zero did at 50 fields. Borrowed versus full CPU
rose 8.64% on short and fell 25.61% on wide by paired medians. Neither
shape cleared the rule in a single round. Both borrowed copies used
less managed allocation than both full copies in every round at both
widths. The paired median savings were 134 and 4,764 B/GET.

[The runner](run.py) uses one executable and one unchanged Http11.dll
from [17c0eade](https://github.com/davidfowl/wirelab/tree/17c0eade/src/csharp).
Server GC on, tiering off, Linux x86-64, four senders, shared CPUs 0–1,
concurrent builds. Each launch checks 1,024 warmup and 4,096 measured
GETs. The [existing driver](../dated/run.py) pins the loaded Kestrel
Core 11.0.1 binary. The [source review](../#3-parse-materialize-and-reuse)
distinguishes generated known-header paths from custom fields. These
X-Field names are custom. Kestrel's general header dictionary and
WireLab's one-field projection offer different access to other fields.
Only the application's observable work is matched. No upstream changes.

As in the [request matrix](../../requests/wire.go), 50 includes Host
and Connection when present. The short case has Host alone until
the 64th GET adds Connection: close. We use example.org and precomputed
three-byte bodies with a [field-dependent lookup](Program.cs.in).
Every reply checks status, length, Date, bytes and expected closure.
No store, hashing or Link output. Batches lasted 149–6,363 ms.
The host, load, response and lifetime differ from earlier comparisons.
This does not settle default-runtime CPU against nginx or sustained
performance. No new CI workload.

## Isolate managed allocation

[The inline probe](Inline.cs.in) references the exact socket-trial
library. [TestConnection](../../../../tests/library/csharp/TestConnection.cs)
supplies already available bytes and captures all replies. Both runs of
1,024 requests per cell reported [identical thread-local counts](inline.csv)
after 128 warmups. Each batch creates one hosted connection and ends at
MaxRequests. Every callback completes synchronously. A fixed read-only
reply avoids counting new response objects. The wire image and endpoint
plan are built before measurement. The probe checks every status and
body, selected field counts and values. The socket tests cover framing.

| Requests per connection | Fields | Full B/GET | Projected | Buffered route | Borrowed route |
|---:|---|---:|---:|---:|---:|
| 1 | Short | 800 | 864 | 568 | 480 |
| 1 | 50 | 5,504 | 936 | 640 | 552 |
| 64 | Short | 233 | 194.625 | 190 | 102 |
| 64 | 50 | 4,937 | 266.625 | 262 | 174 |

* [Field](../../../../src/csharp/Server.cs) validates before omitting
  unselected application values. Protocol fields still get processed.
  HeaderScratch.Finish copies captured fields into an owned array.
  Projection avoids constructing many names and values as well.
* [ServeProjectedConnectionAsync](../../../../src/csharp/HttpServer.cs)
  binds an application per hosted connection. [EndpointPlan](../../../../src/csharp/Endpoints.cs)
  binds once. That step differs by 296 B per connection here.
  ListenProjectedAsync binds once per listener, so the hosted difference
  does not predict the same saving on sockets.
* [DispatchAsync](../../../../src/csharp/Application.cs) skips creating an
  owned HttpRequest on the borrowed path. The 88 B/GET difference across
  all four pairs is consistent with this. The handlers also differ in
  signature and access through a span versus a list. This comparison
  cannot assign the CPU difference to one instruction.
* A separate retention check sends four distinct values on one connection
  and inspects them after completion. The borrowed handler copies its
  selection during the call. Substituting the last selection for the
  first was detected on all four paths. Identical values alone could
  hide reuse of the wrong list.

## When correct bodies hide incorrect selection

The short timing input has neither X-Field-24 nor X-Field-25. The wide
input has both with the same value. Reading just the first occurrence
or choosing the neighboring field passed **all ordinary inputs**.
[Additional controls](controls.txt) vary case, whitespace and values.
Two occurrences around one unrelated line give 64 combinations. A
single occurrence plus the neighbor gives another 16. The first-only
handler differed on 32 and zero respectively. The wrong-name handler
differed on 36 and ten.

[Lean](Fields.lean) proves the full scan and ordered selection have the
same accumulator for every list of classified lines. This assumes
correct name classification and trimming, existing single-reader order
and immutable input. It does not prove the parser or any scheduler.
The executable model supplies the response codes for actual handler
checks. All five unaltered paths agreed. Only eight duplicate probes
distinguish the ordered payloads. The other 56 yield the same fallback.
Even an exact body match cannot reconstruct the list.

Reviewer shutdown_review independently rebuilt [95745122](https://github.com/davidfowl/wirelab/tree/95745122)
and checked the control runs in a separate archive. They reproduced
the single-line extension, Lean and all 32 allocation rows, then
confirmed retention and independently calculated the paired counts in
[5803f6af](https://github.com/davidfowl/wirelab/tree/5803f6af).
Build hashes can differ across directories. The reviewer changed one
wrong body without changing its mismatch count. Replay initially
accepted this. The [new tests](test_fields.py) check exact altered
codes too. Plausible allocation-counter edits still pass. The reviewer did not
repeat the performance timings.

## Repeat

Use the [matched host toolchain](../dated/#reproduce-on-linux-x86-64)
and a fresh output location. The host here denied private namespaces,
so we reserved loopback ports with the same locks without the wrapper.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=bench.scale.kestrel.fields
python -B -m unittest "$m.test_fields" bench.scale.kestrel.dated.test_report bench.scale.kestrel.reuse.test_reuse
python -B -m "$m.report"
out=$(mktemp -d)
python -B -m "$m.build" "$out/apps"
python -B -m "$m.inline" "$out/apps"
dotnet "$out/apps/inline/Inline.dll" retain
dotnet "$out/apps/inline/Inline.dll" > "$out/inline.csv"
mkdir -p ../scratch/wire
measure_fields() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -m "$m.run" "$out/apps" "$@"
}
measure_fields controls > "$out/controls.txt"
measure_fields smoke > "$out/smoke"
for i in 1 2 3 4 5; do
    measure_fields full --round "$i" >> "$out/trials.jsonl"
done
python -B -m "$m.report" "$out"
```
