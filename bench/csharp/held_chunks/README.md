# When does one extra payload byte double the held buffer?

Eight .NET 11 writers generate one chunk each. At **65,528 payload bytes**
they hold 512 KiB of large pooled buffers together. At **65,529** they hold
1 MiB. The four hex digits and two CRLF pairs add eight bytes to each
payload. The last byte crosses the 64 KiB bucket boundary.

[Stock capture](fixture/stock.csv) · [Private reservation change](fixture/aligned.csv) · [Build hashes](fixture/builds.json) · [Early return](fixture/early.txt)

At [f67fac1](https://github.com/davidfowl/wirelab/commit/f67fac1abd07cec445ea3f95ddfe19f021151958)
the [three rebuilt libraries](fixture/merged.json) had different assembly
hashes. Both CSVs matched the originals byte for byte, and the early
return control produced the same recorded failure. The two manifests
refer to the same files in `fixture/`.

## Which bytes were still held?

Counts below are KiB across eight simultaneous payload writes. Only
shared byte-pool rentals of at least 64 KiB enter the three pool columns.
Rented bytes count each lease, even when the same array is rented again.
The cancellation and completion runs gave identical storage counts.

| Payload bytes each | Stock rented | Stock returned before hold | Stock held | Private variant rented and held |
| ---: | ---: | ---: | ---: | ---: |
| 65,528 | 512 | 0 | 512 | 512 |
| 65,529 | 1,536 | 512 | 1,024 | 1,024 |
| 65,530 | 1,536 | 512 | 1,024 | 1,024 |
| 65,531 | 1,024 | 0 | 1,024 | 1,024 |

[The generated path](../../../src/csharp/HttpResponseBody.cs) writes
the size line, fills the payload and appends CRLF. In the former writer at the middle two
sizes, [Reserve](../../../src/csharp/ResponseBuffer.cs) rents 64 KiB for
the size line plus payload. Appending the final CRLF forces a larger
rental and copies that prefix. At 65,531 the payload already forces
the larger rental.

In the aligned build the payload reservation also makes room for the
last CRLF. The writer still sees exactly the requested span. This saves
512 KiB of rental traffic at the two middle sizes. **No held capacity
was saved.** The experiment does not measure allocation rate, CPU, process
RSS or kernel memory. The original #178 comparison used a private change.

## Production reservation (#190)

At [b140593](https://github.com/davidfowl/wirelab/commit/b140593d3bafbd495befc52c7cebc134c9e50ee5)
the aligned build uses the production library. The runner reconstructs
the former writer in the disposable stock copy. [These builds](production/builds.json)
produced the same CSVs and early-return failure as the original experiment.
See [timing and allocation measurements](../../dotnet/chunk_reserve) for the
separate synchronously completing workload.

```sh
source env.sh
python bench/csharp/held_chunks/run.py --replay bench/csharp/held_chunks/production
python -m bench.csharp.held_chunks.controls
```

The direct producer check exercises three bytes and two lengths where
adding the final CRLF would overflow a signed 32-bit integer. Reviewer `review139`
noted that neither reaches the separate addition of the prefix. At
`int.MaxValue - 11` the payload and final CRLF fit, but the eight hex
digits and first CRLF take the total one byte over. All three lengths fail before the payload callback, a large rental or a transport
write. The size line can still use a small buffer. A separate build omits
the slice limiting the callback to the payload. Its three-byte generator
sees five bytes and the check rejects it.

Two controls separate framing from caller storage.

* Fixed-length generated responses rented and held 512 KiB across the
  eight writers at every size.
* Borrowed chunked responses passed eight distinct, exact-size application
  arrays to the transport, totaling 524,224–524,248 bytes. The prefix and
  suffix travel separately. No large shared byte rental was observed.
  Smaller framing, response head and input buffers fall outside the count.

## Which operation owns a buffer?

[The driver](Program.cs.in) runs the public ServeConnectionAsync API on
eight independent caller-owned streams. Each has a GET and a pipelined
successor. [The transport](HeldStream.cs.in) suspends the write containing
the payload, verifies the bytes in place and checks them again at release.
Generated chunks arrive in one write. Borrowed payloads follow a separate
size line. The sample requires eight incomplete sessions, distinct backing
arrays, and no successor dispatch.

In each cancellation wave, cancelling the host signals all eight writes.
The transport deliberately retains the memory until released. The driver
checks the leases again, then releases the writes and requires cancellation
without a completed payload, terminal chunk or second response. Each
following wave uses fresh connections. It must succeed with complete
framing and eight verified successor replies. All observed large rentals
were balanced after each wave. Across the two builds this covers 384
payload writes and 192 successful successors.

[The observer](Rentals.cs.in) compares pending array identities with the
outstanding pool events, tagging each rental with a generation. A private
control returns the buffer immediately after starting the write. The
observer rejected this build at the first hold.

Reviewer replay151 reproduced both CSVs and all six assembly hashes at
cffb9b8. A return between the final content check and write completion
escaped those snapshots. The observer now records the transport task for
each sampled lease and checks completion when the pool reports a return.
An additional control returns a rental after the last sample while that
task is still pending. Its final balance is zero and the check rejects it.

The event source uses
hash codes. We reject duplicate live IDs and unmatched returns, assume no
undetected collisions or unrelated large byte-pool activity, and rely on
runtime event ordering. The probe itself retains array references. Pool
return does not imply collection or lower RSS.

## Reproduce #178

Run from the repository root with the pinned SDK and Lean.

```sh
source env.sh
d=bench/csharp/held_chunks
python "$d/run.py" --keep "$(mktemp -d)/waves"
python "$d/run.py" --replay "$d/fixture"
python -m unittest bench.csharp.held_chunks.test_run
```

[The runner](run.py) builds disposable copies of the library and driver
for each treatment. Replay checks the schedule, successor counts and
build metadata including the digest of each capture, then asks [Lean](ChunkCapacity.lean) to check each row
against the modeled capacities. A control that treats returned bytes as
still live fails even when the sums balance. Hashes identify the builds
recorded by the driver. Replay alone cannot authenticate a capture.

The proof covers exactly these four sizes, fresh writers and the observed
power-of-two pool buckets. ArrayPool may supply a larger block. The model
does not verify the compiled allocator, runtime cancellation scheduling
or transport. This experiment isolates storage during suspension. See
[occupancy](../../occupancy) for separate TCP queue and progress measurements.

Reviewer replay151 independently rebuilt b140593 in a separate checkout.
Both builds passed the 96-reply setup, the seven harness tests passed and
the 48 waves reproduced the original CSVs. The reviewer found that always
reserving two extra bytes for fixed writes escaped the four original
sizes. Run `python -m bench.csharp.held_chunks.fixed` to see the difference
at 65,536 bytes. Eight fixed writes held 512 KiB in production and 1 MiB
with the unconditional reservation. Both treatments returned all leases
and had eight successors on success and zero on cancellation. This extra
case is a runtime observation outside the four-size Lean proof.

Reviewer `review139` independently reproduced both replays and the
65,536-byte fixed control at 0a541ae. Changing the prefix addition to
throw a different exception on overflow passed the two original
extreme lengths. The new one-byte-over case detects it. The private
control still guards the addition before any large rental.
