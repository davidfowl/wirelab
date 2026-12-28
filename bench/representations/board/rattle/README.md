# Sharing a task body in native Rattle

[Issue #399](https://github.com/davidfowl/wirelab/issues/399) compares two
private exports of the [board at c4cd58e9](https://github.com/davidfowl/wirelab/blob/c4cd58e95999fa740bac07f7a85496121369bca1/src/rattle/examples/apps_board.rs#L64-L115).
A normal GET or HEAD clones the task vector under the board lock, even
though HEAD omits the body on the wire. A matching conditional GET exits
before the clone.

The [candidate](build.py) moves the upload vector into an `Arc<Vec<u8>>`
on a successful PUT. A read calls `Response::shared(200, task.text.clone())`
under the same lock. The cloned reference keeps that revision alive if a
writer replaces the entry during transmission. The [existing library](https://github.com/davidfowl/wirelab/blob/c4cd58e95999fa740bac07f7a85496121369bca1/src/rattle/src/lib.rs#L759-L778)
charges the whole parked reply to the pending byte limit. Both examples
still bound and finish uploads, drain reads, check conditions, serialize
updates and construct headers and validators in the same places. No API
changes or new storage in the server are needed.

## Reproduce

Use the [pinned compiler](../../../../scripts/setup-rattle.sh) installed
beside the checkout. From the repository root on Linux x86-64, with a
fresh private output directory, run

```sh
source env.sh
mkdir -p ../scratch/wire
out=$(mktemp -d "$PWD/../scratch/wire/board-rattle.XXXXXXXX")
dir=bench/representations/board/rattle
python -B "$dir/build.py" "$out"
python -B "$dir/probe.py" "$out"
flock ../scratch/wire/timing.lock python -B -m bench.representations.board.rattle.sample "$out"
```

The build checks the compiler digest, reuses the installation and gives
Bazel a private output base. Each invocation prints the board source and
executable SHA-256 digests. Only `stock` and `prepared` are for timing.
Each accepts a port number and runs the streaming example with 16 workers.
All four binaries use native Rattle 3237c149 with O3 and an unproved app
target. No compatibility build or proof result is involved.

## Capacity per revision

The [separate probes](probe.py) record the task vector at publication,
the inline size of one task and the owned response vector before headers.
The [sample](sample.py) creates a task and replaces it five times,
on one locked loopback connection per variant. It checks status, changed
ETags, returned bytes, lengths for 200 responses, connection reuse and
every probe event. The last PUT sends two 512-byte chunks.

| Upload bytes | Reads per PUT | Task vector capacity, both (B) | Sum of owned response body capacities, stock (B) | Shared (B) |
| ---: | --- | ---: | ---: | ---: |
| 3 | 8 GET | 8 | 24 | 0 |
| 1,024 | None | 1,024 | 0 | 0 |
| 1,024 | 1 GET | 1,024 | 1,024 | 0 |
| 1,024 | 2 GET | 1,024 | 2,048 | 0 |
| 1,024 | 8 GET | 1,024 | 8,192 | 0 |
| 1,024 chunked | 5 GET, 2 HEAD, 1 conditional 304 | 1,024 | 7,168 | 0 |

The inline task shrank from 48 to 32 bytes. The candidate adds one heap
allocation for the reference counts and vector descriptor per successful
PUT, including the write-only case. It also adds atomic reference count
operations on 200 reads. The zeroes mean the shared body occupies no
additional owned response vector. The original bytes stay live until both
the board and any readers release them. Several revisions can overlap.
The sums exclude headers, allocator overhead, Arc storage and unrelated
allocations. They measure neither total allocation traffic nor peak live
memory. Use the ordinary binaries to evaluate CPU, RSS and latency.
