# Rattle representation costs

These are **Rust compatibility measurements** at baseline `d3f4dc5` and the
representation patch. The native compiler was still bootstrapping. No native
timing, proof verdict or allocator result follows from this run.

Each iteration uses a fresh in-memory connection. The client pipelines one
or sixteen GET requests, checks the exact outgoing bytes, and receives a
three-byte response with two ordered fields of the same name. The server
answers GET and HEAD with “Hello World!” and echoes a three-byte POST.
The same probe runs on both builds except that the baseline calls
`Response::text` where the candidate opts into `Response::static_text`.
The probe checks the final bytes except for the variable 29-byte Date.
Controls cover a 65,536-byte batch, one byte over, a forbidden field in
the final request, and negotiated trailers on empty and nonempty text.

## Allocations per batch

[Separate allocator run](allocations.csv), 128 warmups and 4,096 measured
iterations per case. The [counting allocator](alloc.rs) delegates to Rust's
System allocator. Allocations include zeroed allocations. Requested bytes
include the full new size of each reallocation, even if it grew in place.
They measure neither retained memory nor the amount copied.

| Workload | Allocations before → after | Reallocations both | Requested bytes before → after |
|---|---:|---:|---:|
| Client, one GET | 15 → 13 | 3 | 8,563 → 8,525 |
| Client, sixteen GETs | 195 → 163 | 52 | 14,518 → 13,910 |
| Server GET | 17 → 13 | 7 | 9,058 → 8,817 |
| Server HEAD | 17 → 13 | 7 | 9,059 → 8,818 |
| Server POST echo | 16 → 16 | 7 | 8,841 → 8,841 |

For each request the client formerly copied a 30-byte encoded head into
the batch and retained an unused eight-byte version string on the parsed
response. The new encoder appends to one uncommitted batch, preserving local
rejection before any write. Static text avoids materializing the 12-byte
payload and the 12-byte name and 25-byte value of Content-Type as separate
owned data. The writer still serializes that field and includes it in the
field limit. These are source-level copy counts for this particular input.
The public owned headers and buffered body API are unchanged. An opt-in
static reply exposes an empty body vector and adds the implicit media type
at serialization. Callers needing mutable contents should use the owned API.

[Wall-clock timings](timing.csv) used separate uninstrumented binaries,
alternating the first arm in each of eight pairs on CPU 3 during concurrent
builds. Median paired changes in ns per batch were −37 (one GET), +432
(sixteen), +1,611 (server GET), −182 (HEAD), and −1,348 (POST). Server GET
improved in just one pair. The identical POST control also varied widely.
Treat these as noisy observations. A speed improvement is unestablished.

## Reproduce

Use the two `src/rattle` directories as inputs from the repository root.
The recorded compatibility compiler was rustc 1.100.1 (20ddd0171).

```sh
source env.sh
before=../wirelab-rep-base/src/rattle
after=src/rattle
driver=bench/representations/rattle/run.py
taskset -c 3 python "$driver" "$before" "$after" ../scratch/timing.csv --compat
python "$driver" "$before" "$after" ../scratch/allocations.csv --compat --allocations
```

For a native run omit both flags. The driver uses disposable Bazel workspaces
and checks each executable against its verdict before timing. It never
selects a compatibility compiler automatically. The allocator wrapper is
only compiled for the explicit Rust allocation run.

## Did GET use more CPU?

The [separate CPU run](cpu.csv) used eight alternating pairs per case on
CPU 3 with the same Rust compatibility compiler and in-memory assertions.
Each process ran one timed workload. The driver added a case selector before
the warmup loop and used the difference in Linux child user plus system CPU
across that one process. No allocation counters were linked. CPU includes
startup, setup, controls, 128 warmups and teardown. Elapsed time covers the
measured loop only. Both are divided by the measured batch count.

All times below are ns per batch, rounded to the nearest ns. Changes are
medians of within-pair differences. Negative values favor the candidate.

| Workload | Batches/process | Median CPU before → after | Paired CPU change | Lower CPU | Paired elapsed change | Lower elapsed |
|---|---:|---:|---:|---:|---:|---:|
| Client, one GET | 65,536 | 2,095 → 2,014 | −109 | 7/8 | −166 | 6/8 |
| Client, sixteen GETs | 8,192 | 21,257 → 20,970 | +461 | 4/8 | +1,528 | 3/8 |
| Server GET | 65,536 | 3,019 → 2,824 | −160 | 8/8 | −24 | 4/8 |
| Server HEAD | 65,536 | 3,029 → 2,729 | −126 | 6/8 | +915 | 3/8 |
| Server POST echo | 65,536 | 2,868 → 3,095 | +107 | 2/8 | +225 | 3/8 |

GET used less CPU in every pair. The earlier elapsed slowdown did not repeat
consistently. Elapsed wins split evenly, so these runs cannot identify why
the shorter test slowed down or establish a wall-clock improvement. The POST
control used more CPU in six pairs. The sixteen-request pipeline's allocation
savings produced no consistent CPU benefit here. These observations apply
only to the compatibility binaries on this shared host.

From the repository root, using the same before and after paths as above:

```sh
python bench/representations/rattle/cpu.py "$before" "$after" ../scratch/cpu.csv --cpu 3
```
