# What if six readers keep old versions alive?

**The number of distinct versions matters.** The [direct writer](DIRECT.md)
lets GETs share immutable bytes. With six slow readers on one version,
it saved about 6 MiB against copying into each response. When each
reader held a different version, the median saving fell below 1 MiB
in both runs. Allow for a distinct version per active reader when
budgeting memory, even for a single key.

## Same requests, different order

Each run starts a fresh comparison store on eight Blood workers. One
writer creates a 1 MiB value and checks it with GET. Six other sockets
each read a GET head and exactly 64 body bytes, then pause.

- **One version.** Start all six readers, then replace the value six times.
- **Six versions.** Start one reader before each of the six replacements.

The writer verifies the final value with a full GET before we measure
memory. Each paused reader then finishes its original version and gets
the final bytes on its original connection. Every PUT, head, body and
successor was checked. The schedules change when work occurs as well
as how many versions the readers share.

| Old versions | Build | PSS while paused, KiB | PSS after reuse, KiB | CPU per batch, ms | Median PUT, ms | Slowest PUT, ms |
|---|---|---:|---:|---:|---:|---:|
| One | Current | 11,533 / 11,849 | 11,871 / 12,115 | 89.88 / 84.64 | 2.57 / 2.17 | 11.92 / 24.26 |
| | Staged | 12,303 / 11,339 | 12,309 / 11,863 | 97.36 / 62.61 | 3.12 / 1.59 | 153.92 / 22.28 |
| | Direct | 5,715 / 5,327 | 4,695 / 4,307 | 83.92 / 68.00 | 2.62 / 2.17 | 25.48 / 25.55 |
| Six | Current | 10,961 / 10,703 | 11,237 / 11,233 | 74.25 / 79.94 | 2.47 / 1.90 | 16.36 / 22.19 |
| | Staged | 10,895 / 10,451 | 11,293 / 11,359 | 99.65 / 63.09 | 3.86 / 2.23 | 167.46 / 67.10 |
| | Direct | 9,893 / 9,877 | 3,733 / 3,719 | 88.04 / 62.13 | 3.73 / 1.83 | 27.07 / 45.77 |

[First](pressure.jsonl) / [repeat](pressure-repeat.jsonl). Each series
covers all six orderings of the builds. Memory and server process CPU
are medians of six batches. PUT latency covers the client's send through
the 204, pooling 36 replacements per cell. The batch CPU window includes
six replacements and 13 GETs after warmup. The processes share a host.
The worst staged PUT took 167 ms in the first series. The timing order
varied, so keep [#297](https://github.com/davidfowl/wirelab/issues/297) open.

Within matched rounds, staged minus direct PSS while paused was positive
in all 24 pairs. Median savings were 6,022 / 6,136 KiB for one version and
884 / 570 KiB for six. PSS includes allocator retention and excludes
kernel socket buffers. These are samples, with no peak or steady-state
bound.

## Could the kernel have accepted the entire reply?

We reduced the receive buffer and advertised segment size on the six
client sockets only. Linux reported 16,384 and 1,012 bytes respectively.
[The runner](pressure.py) reads each server's TCP transmit queue first,
then the corresponding client's unread byte count. The clients use
unbuffered reads until the pause.

Assume every accepted body byte at the first sample was either still
in the transmit queue or acknowledged, and every acknowledged byte had
reached the client by the second sample. Then an upper bound is

```text
64 consumed body bytes + server TX queue + unread client bytes
```

Overlap can count bytes twice. All 432 large replies still had data
left to hand off after replacement. The bounds ranged from 113,263
to 149,695 bytes. All 36 small controls reached exactly 4,096 bytes
by this calculation, so the test could not establish partial handoff
for them. Equality alone cannot establish completion either.

[Lean](Snapshot.lean) proves the arithmetic under those assumptions.
Omitting consumed bytes from the comparison breaks the proof. The
kernel accounting and the mapping from socket samples to the model
remain trusted. A queue sample cannot identify a particular allocation.

## Cancellation after a partial write

The [native test](cancel_tests.blood) runs a separate schedule on the
experimental Blood writer. The client pipelines two GETs. After reading
the first head and 64 bytes of an 8 MiB body, it cancels the serving
scope and waits for the task to stop **before** it reads again.

- The writer reported one `Cancelled` exchange. The I/O result uses
  `TimedOut` for both expiry and cancellation. The test checks the
  recorded outcome and requires a stop inside the 10 s observation
  window, before the 30 s write deadline.
- No flush or second dispatch occurred. The strong reference count
  was two just before cancellation and one after the task joined.
- Through EOF the client saw an exact, incomplete body prefix.
  At 589fa5df eight uncached runs delivered 3,919,791 bytes six times and
  4,015,023 bytes twice. A fully buffered response would fail this
  test. The host's TCP send buffer maximum was 4 MiB.

[RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8)
makes the short fixed-length response incomplete. The one-outcome and
reference-release rules are local. Reporting cancellation as the current
timeout phase made the native outcome assertion fail. All 28 native tests
passed after restoring the implementation. Reviewer `admission_gap_reviewer`
independently rebuilt this test from 589fa5df, checked the Lean proofs
and observed 3,919,791 bytes through EOF.

The `interrupted` theorem gives the prefix and the remaining obligation
for one exchange assuming ordered sends and stable ownership. The test
samples reference counts. Neither covers every interleaving. The live
library is unchanged.

## What if PUT succeeds just before cancellation?

[The combined test](replace_tests.blood) has two TCP connections to the
same store. A wrapper counts dispatches and outcomes. The store handles
the requests and the server writes the replies. The test keeps one extra
reference to the old bytes so it can inspect the count and compare the
prefix through EOF.

| Observation | Owners of the old version | Count |
|---|---|---:|
| The first reader has the head and 64 bytes | Store, writer, test | 3 |
| The second connection has received 204 and EOF for PUT | Writer, test | 2 |
| Cancellation has finished and the writer has joined | Test | 1 |

The PUT completed first. The GET ended as cancelled, with no flush and
no dispatch of its pipelined successor. The old prefix matched byte for
byte. A fresh store lookup returned `new`, with just the store and that
lookup holding references. This checks the old owner's release, leaving
actual deallocation to the runtime after the test drops its reference.

Eight uncached runs of each schedule passed at 779dfd1f. With replacement,
seven delivered 3,919,791 bytes before EOF and one delivered 4,015,023.
Without replacement the split was three and five. As a negative control,
we changed the replace branch to release the incoming value and return
a share of the old one. PUT still acknowledged 204. The cancellation-only
test passed and the combined test failed. Restoring the slot swap brought
all 29 native tests back to green. Reviewer `admission_gap_reviewer`
rebuilt 779dfd1f from a fresh archive and observed 3,919,791 bytes
in each schedule. Those bytes could all have entered TCP before PUT.
The earlier queue measurements cover resumed writes after replacement
in a separate run without cancellation.

This is a hosted connection test. It seeds the initial 8 MiB value in
the store directly, outside the request-body size limit. The replacement
uses a three-byte HTTP PUT. Listener scheduling under sustained load
and other cancellation points remain open.

## Reproduce

Replay the captures and check the proofs from the repository root.

```sh
source env.sh
m=bench.blood.profile.copy.snapshot
p=bench/blood/profile/copy/snapshot
python -B -m unittest "$m.test_direct"
python -B -m "$m.pressure" --report "$p/pressure.jsonl"
python -B -m "$m.pressure" --report "$p/pressure-repeat.jsonl"
lean -DwarningAsError=true "$p/Snapshot.lean"
```

For the native cancellation test use Linux, Blood 0.0.19 and private
loopback as in the [profile setup](../../#reproduce). A temporary
archive keeps the patches out of the live tree.

```sh
root=$PWD
work=$(mktemp -d)
v=comparison/boundary/blood
git archive 779dfd1f -- '*.blood' | tar -xC "$work"
(
  cd "$work"
  git apply --include="$v/main.blood" "$root/$p/store.patch"
  git apply "$root/$p/direct.patch"
  cp "$p/cancel_tests.blood" src/blood/
  cp "$p/replace_tests.blood" "$v/"
  cd "$v"
  BLOOD_NO_VERDICT_CACHE=1 python "$root/tools/netns.py" blood test \
    --engine native --show-output -k 'cancelling a partial binary GET'
)
```

In a disposable copy, change the cancellation return in `failure` in
`src/blood/outcomes.blood` from `.Cancelled` to `exchange.phase` to
challenge the test. For new memory captures build the three stores
as in [Direct](DIRECT.md#replay-and-rebuild), then use the same
`$job` and isolated loopback setup.

```sh
python tools/netns.py python -B -m "$m.pressure" --current "$job/current" \
  --staged "$job/staged" --direct "$job/direct" > "$job/pressure.jsonl"
python -B -m "$m.pressure" --report "$job/pressure.jsonl"
```
