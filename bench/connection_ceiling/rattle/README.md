[Connection memory](../) / [Sizing](../../../spec/CONNECTIONS.md#how-much-memory-does-a-server-need) / [#447](https://github.com/davidfowl/wirelab/issues/447)

# What does a parked Rattle connection cost?

**Keep an allowance for parked sockets even when the worker count stays
fixed.** With eight workers, median process RSS rose 224 KiB between 32
and 512 idle peers. With a fixed pool of 162 workers, each additional
busy peer holding both large field sections and a reply cost about
648–668 KiB. These figures answer different questions.

## Eight workers, up to 512 idle connections

| Open peers | Median RSS | Range | Median CPU per run |
|---:|---:|---:|---:|
| 32 | 1,636 KiB | 1,636–1,640 KiB | 15.84 ms |
| 160 | 1,728 KiB | 1,724–1,732 KiB | 25.40 ms |
| 512 | 1,860 KiB | 1,804–1,876 KiB | 53.42 ms |

We [chose before running](https://github.com/davidfowl/wirelab/issues/447#issuecomment-8209125573)
to count idle growth separately if the low and high ranges did not
overlap. The slope from 32 to 160 was 0.72 KiB per extra peer. From 32
to 512 it was 0.47 KiB. A single constant per socket would hide the
difference.

If starting from a warmed process with no connected clients, the three
512-peer runs grew by 628, 632 and 640 KiB. Include that observed growth
when planning for this workload. If the baseline already includes those
idle sockets, counting them again would double count some memory.
The baseline includes a listener configured for 512 connections and
one completed probe. The kernel's TCP memory is outside these figures.

## Same 162 workers, more busy requests

Each pair below keeps 512 connection slots and 162 workers in **both**
processes. Two workers remain available even at 160 blocked handlers.
Each RSS column is a median in KiB. Divide the difference by 128 for the
last column. These are separate runs from the idle measurements.

| Held by the application | Field shape | 32 peers | 160 peers | Added KiB per peer |
|---|---|---:|---:|---:|
| Request head | 96 short | 12,304 | 49,980 | 294.34 |
| Request head | 15 long | 11,532 | 46,188 | 270.75 |
| Trailers | 96 short | 12,432 | 50,648 | 298.56 |
| Trailers | 15 long | 11,788 | 47,428 | 278.44 |
| Both and a streamed reply | 96 short | 23,288 | 106,216 | 647.88 |
| Both and a streamed reply | 15 long | 23,968 | 109,532 | 668.47 |

The result includes stack pages touched as workers get busy, allocator
state and application-created response fields. Keep the existing worker
estimate for mixed traffic. Adding this whole slope to it would count
some of the same memory twice. These short trials cannot settle the
[long-run miss with 64 workers](../../../spec/CONNECTIONS.md#how-much-memory-does-a-server-need)
or guarantee an upper bound.

## What was actually held?

The [driver](run.py) starts one fresh process for each of 15 conditions
in each of three rounds, reversing order in round two. On 30 December
2026 all 3,456 held exchanges completed and all 5,568 sockets, including
2,112 idle ones, answered a follow-up GET.

- Idle peers finish a small GET before sampling. Each active peer
  reaches the handler or producer before sampling. A counter observes
  how many are waiting at the release gate.
- The [shared generator](../run.py) sends 65,536 bytes per large request
  head or trailer section. Each single-section test first requires a
  refusal for one extra byte. No decoded body is needed.
- With both sections full, each peer reads 90 response fields with 700
  bytes of padding each and the first byte of the body. The producer
  keeps the request alive until release. The driver checks the second
  byte after release. These response fields occupy roughly 63 KiB.
- The [45 rows](results.csv) record Linux `smaps_rollup` RSS one second
  after readiness, plus the kernel's `VmHWM` estimate at that point.
  CPU includes server startup, checks, release, reuse and termination.
  On this shared Linux 6.18.64 x86-64 host with a four-core quota, the
  same 160-peer trailer case ranged from 190 to 1,360 ms of server CPU.
  Use the CPU samples for context only.

The [offline controls](test_run.py) reject a lost idle connection, an
unfinished response, a duplicate row and a change in pool size. This
experiment excludes large body transfers and sustained traffic.

## Reproduce on Linux

Use [c712b68e](https://github.com/davidfowl/wirelab/tree/c712b68ea4005fece2e7debb8e4d34f01262d3d4)
for the server. The [application](ceiling.rs) uses the public buffered
`Server::serve` API. It replaces the hello example only in a temporary
tree. The committed listener and its build definition stay unchanged.

From the checkout containing this measurement, with the pinned tools
installed and user namespaces enabled, run

```bash
set -eu
source env.sh
work=$(mktemp -d "$PWD/../ceiling.XXXXXXXX")
rev=c712b68ea4005fece2e7debb8e4d34f01262d3d4
git archive "$rev" src/rattle conformance | tar -xC "$work"
cp bench/connection_ceiling/rattle/ceiling.rs "$work/src/rattle/examples/hello.rs"
(cd "$work/src/rattle" && bazel build --lockfile_mode=error :hello)
bin="$work/src/rattle/bazel-bin/hello"
cmp "$bin" "$bin.verdict"
sha256sum "$bin"
python -B tools/netns.py python -B -m bench.connection_ceiling.rattle.run \
    "$work/results.csv" --binary "$bin"
```

For the saved run we replayed the native compiler actions from the
[RC2 build graph](../../../evidence/server_build/75667cb5/interop/#inputs-and-scope).
The Rattle tree is unchanged between RC2 and this revision. We checked
the graph and cached library sources, then reran Interface, Bodies,
Contracts, Theorem and Typing for `http11` and Bodies, Theorem, Verdict
and Publish for the substituted example. The compiler, standard library
and unchanged typed dependencies came from cache. The executable matched
its verdict. This checks build identity. It gives no proof of an RSS bound.

| Input | SHA-256 |
|---|---|
| Compiler | `f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0` |
| Action graph | `711e98321c4d1d6f9a03f03eb9901036c5887d612d5514774e51a126b53a09bb` |
| Application source | `aed59ab61e1d2c414fdddcbf25b6b0f7f07c631b14e66143d7c5d46a18dd3121` |
| Executable | `9e9d8424ad08813ddeff24e7db1c666cb964ae15b269f070070e879dd1ddb545` |

To check the saved rows without a build, run

```bash
python -B -m bench.connection_ceiling.rattle.run bench/connection_ceiling/rattle/results.csv
python -B -m unittest bench.connection_ceiling.rattle.test_run
```
