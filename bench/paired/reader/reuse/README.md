# How often did a suspended reader reuse a box?

With eight TCP clients splitting a GET inside Host, the .NET 11
`RequestLine` method reused a previously seen state machine box on
**99.4% of its object-backed calls** in all four captures. One layer
deeper, `ReadLineBytes` reused a box on **33.5% to 41.3%** of its
object-backed calls. No object repeated in any of the three methods when we removed
their pooling attributes in a private build.

[First traces](first/waves.jsonl.gz) · [Repeat traces](repeat/waves.jsonl.gz) · [First hashes](first/builds.json) · [Repeat hashes](repeat/builds.json)

## Where did the reader suspend?

Four fresh processes per row and capture. Each process ran eight waves
of 64 GETs per lane, one outstanding per connection. The split arm makes
two writes with a requested 1 ms delay after Ho. TCP can combine writes.
Every request has three lines including the final empty line. Reuse is (backed − distinct) / backed.

| Pooled, eight lanes | Calls | With box | Distinct | Registrations | Changed thread | Reused on another caller |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First, whole, Fill | 16,384 | 15,693 | 202 | 15,660 | 7,447 | 7,320 |
| First, whole, ReadLineBytes | 49,152 | 0 | 0 | 0 | 0 | 0 |
| First, whole, RequestLine | 49,152 | 15,660 | 189 | 15,632 | 7,414 | 7,289 |
| First, split, Fill | 32,629 | 32,232 | 194 | 32,196 | 18,021 | 17,901 |
| First, split, ReadLineBytes | 49,152 | 16,234 | 9,995 | 16,230 | 12,486 | 4,463 |
| First, split, RequestLine | 49,152 | 32,192 | 185 | 32,182 | 18,005 | 17,890 |
| Repeat, split, Fill | 32,727 | 32,517 | 193 | 32,481 | 17,352 | 17,193 |
| Repeat, split, ReadLineBytes | 49,152 | 16,325 | 10,850 | 16,324 | 13,811 | 4,314 |
| Repeat, split, RequestLine | 49,152 | 32,480 | 184 | 32,465 | 17,331 | 17,178 |
| Merged, split, Fill | 32,453 | 32,129 | 199 | 32,095 | 17,674 | 17,530 |
| Merged, split, ReadLineBytes | 49,152 | 16,024 | 10,064 | 16,024 | 10,813 | 3,903 |
| Merged, split, RequestLine | 49,152 | 32,095 | 192 | 32,084 | 17,661 | 17,523 |
| Reflection, split, Fill | 32,441 | 32,159 | 192 | 32,132 | 19,459 | 19,321 |
| Reflection, split, ReadLineBytes | 49,152 | 16,020 | 9,399 | 16,013 | 10,611 | 4,268 |
| Reflection, split, RequestLine | 49,152 | 32,125 | 179 | 32,118 | 19,440 | 19,313 |

On [the merged server](merged/builds.json) at 97a7b5a the
[third capture](merged/waves.jsonl.gz) measured 37.2% reuse in the
eight-lane split line reader. The [fourth capture](reflection/waves.jsonl.gz)
used [read-only reflection](reflection/builds.json) at a4a5615 and measured
41.3%. With one lane the four percentages were 86.5, 88.2, 88.9 and 87.0.
The first read goes through Fill before RequestLine calls ReadLineBytes.
Reading a partial field can require another Fill inside ReadLineBytes.
[The earlier controlled transport](../README.md) measures bytes saved
with a fixed schedule. These TCP observations cannot explain the cause
of a missed reuse or the small-response CPU gap in #5.

## Three different observations

* **Backed** means the returned ValueTask had a non-null backing object.
  A reference identity seen earlier in that method and process counts as
  reuse. A first observation does not establish when an allocation occurred.
  These counts give a lower bound on reuse without observing pool internals.
* **Registration** means the calling awaiter actually registered a
  continuation. A callee can suspend and finish before the caller checks
  completion. For example, 33 first-capture whole Fill calls above had
  backing objects without a registration.
* **Changed thread** compares the thread observing this return value
  with the one entering GetResult. The last column instead compares
  the current and previous callers of the same box. Replay also reports
  cross_consumer, comparing the previous GetResult thread to the new
  caller. Only 23 first-capture split RequestLine checkouts differed by
  that measure. No thread identifier reveals a CPU or a cache location.

[The probe](ReaderProbe.cs.in) uses a private .NET 11 field, forwards
each await once, keeps strong references and takes a lock. This changes
scheduling, JIT code and memory retention. Clients share the process.
The first three captures used a private field accessor. Current builds
use reflection on a boxed copy with unsafe blocks disabled. Copying the
ValueTask for observation introduces additional allocations. Tiered
compilation is off. Other builds ran concurrently. No allocation, throughput or production latency
comparison follows from these builds.

## Reproduce #181

```sh
source env.sh
pkg=bench.paired.reader.reuse
d=bench/paired/reader/reuse
python -m unittest "$pkg.test_report"
for run in first repeat merged reflection
do
    python -m "$pkg.run" --replay "$d/$run"
done
python tools/netns.py python -m "$pkg.run" --keep "$(mktemp -d)/new"
```

This host denied namespaces, so the driver used ephemeral loopback ports
without the launcher. The [driver](Driver.cs.in) checks all 73,728 replies
and 1,152 connections per capture, including EOF at the request quota and
graceful shutdown. The first two captures have matching hashes for each
corresponding binary. Each launch starts a new process. The pooled build ran first in
pairs one and four, second in pairs two and three.

[Replay](report.py) recomputes counts from each tuple of box ID, caller
thread, consumer thread and registration flag. [Lean](Reuse.lean) proves
the counting partition and distinctness using an ordered history. Replay
also checks the first twelve recorded observations per method in the first
pair of each schedule against that model. The runtime, private field
layout, probe and capture remain trusted.

Reviewer replay151 reproduced the first capture analysis at d660785 and
matched all four hashes in fresh split trials. Removing three Fill calls
still passed the original isolated counts. Replay now checks that the
initial reads plus the nested line suspensions fit within the Fill count.

Reviewer observer_review independently checked all four captures. Replay
accepted an extra Fill registration in a 512-request launch with 438
backed RequestLine calls. Adding a nested Fill to the altered counts
initially hid the error. But no ReadLineBytes call had a backing object,
so none could have registered a continuation.

The [interval theorem](Reuse.lean) checks whether some split between
initial and nested registrations satisfies the aggregate constraints.
Each backed line requires at least one nested registration and can use
at most 15. The initial read supplies at least one byte of the 16-byte
request line, and both other lines are shorter. Every suspended head
awaited an initial Fill, a line or both. The test also rejects removing
a necessary line registration. These bounds depend on this exact GET
and one outstanding request per connection. They cannot recover the
actual parent of each read.
