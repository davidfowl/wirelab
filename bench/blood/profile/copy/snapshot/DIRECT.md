# Can Blood send a selected binary value without staging it?

**Yes. The repeatable benefit was memory.** On 1 MiB replies, keeping
one immutable reference through the write reduced end PSS by 8,056–8,184
KiB compared with staging the same selection. At 64 KiB it saved
432–460 KiB. Direct writes used less memory in all 16 large-reply pairs.
We kept this [prototype](direct.patch) separate from the live listener.

With [six paused readers](PRESSURE.md), the median saving dropped below
1 MiB when each reader held a different version. The follow-up also
checks cancellation during a partial write.

## Why keep the current API?

The choice of control changes the answer. For 64 KiB the direct build
beat the **current store** on both CPU and p99 in seven of eight rounds.
Against the **same snapshot with a copy**, direct had lower CPU in only
two rounds and lower p99 in only two. At 1 MiB, direct p99 was higher
than staged in six rounds and higher than nginx in seven.

At 100 open connections, direct p99 exceeded the current store in five
rounds. At 64 KiB it used less CPU than four-worker nginx in four
rounds. Its median paired CPU ratio to nginx was 1.044. The separate
medians in the table reverse that ranking. Keep the [#297](https://github.com/davidfowl/wirelab/issues/297)
CPU target open. Before considering integration, repeat on a quiet host
with concurrent replacements and slow readers, and check the in-progress
listener changes in [#291](https://github.com/davidfowl/wirelab/issues/291).

## Measurements

[128 fresh process groups](direct.jsonl), four senders, 3,264,000 timed
GETs. Each response was checked through the last byte. Each server occupied
each position twice. The [schedule test](test_direct.py) also checks the
order of adjacent pairs and matches the three control binaries and client
to the [earlier recording](trials.jsonl). These are medians of eight runs,
including medians of per-run percentiles.

| Reply | Server | CPU µs/GET | GET/s | p50 µs | p99 µs | End PSS KiB |
|---|---|---:|---:|---:|---:|---:|
| 3 B | Current | 15.10 | 49,582 | 40.2 | 694 | 1,964 |
| | Staged | 12.22 | 64,324 | 38.4 | 406 | 1,966 |
| | Direct | 14.69 | 49,191 | 40.8 | 593 | 1,960 |
| | nginx ×4 | 25.92 | 31,649 | 58.4 | 1,036 | 8,475 |
| 64 KiB | Current | 61.87 | 17,027 | 105.4 | 1,528 | 2,546 |
| | Staged | 37.14 | 25,616 | 94.5 | 1,220 | 2,546 |
| | Direct | 34.72 | 25,403 | 81.7 | 1,245 | 2,094 |
| | nginx ×4 | 38.86 | 22,176 | 90.6 | 1,529 | 8,463 |
| 1 MiB | Current | 603.64 | 2,287 | 1,143.8 | 8,785 | 11,200 |
| | Staged | 465.94 | 3,266 | 832.0 | 5,858 | 11,207 |
| | Direct | 556.49 | 2,640 | 948.4 | 7,688 | 3,136 |
| | nginx ×4 | 433.47 | 3,198 | 929.9 | 4,980 | 8,457 |
| 100 open | Current | 14.10 | 51,560 | 33.8 | 636 | 1,966 |
| | Staged | 13.29 | 53,531 | 40.2 | 562 | 1,964 |
| | Direct | 15.61 | 47,728 | 36.6 | 682 | 1,960 |
| | nginx ×4 | 26.88 | 31,510 | 69.8 | 947 | 8,498 |

The [same timing rules](../../#what-we-measured) apply. Client p99 includes
receiving and checking the reply, excluding socket selection and redial.
CPU and throughput include redials. This shared host had substantial
runnable delay. The [nginx reference](../../#follow-up-experiment) uses
sendfile and a longer connection lifetime. nginx reported the same
ignored supplementary group setup failure under the user namespace.
All four workers stayed present. We ran our workload only.

## What changed?

| Build | While holding the store lock | After unlocking |
|---|---|---|
| Current | Select and copy into a response buffer | Write the response |
| Staged | Retain the chosen bytes | Copy into a response buffer, release the reference, write the response |
| Direct | Retain the chosen bytes | Write using that reference, release it when the exchange leaves scope |

[Staged](store.patch) and [direct](direct.patch) use identical PUTs and
the same immutable values. The direct handler returns an optional shared
owner. The default calls the existing selected handler. The encoder still
decides status, content length, trailers, HEAD suppression and coalescing.
Small bodies can still be copied into spare space in the head buffer.
Larger bodies use the [existing paired write](../../../../../src/blood/transport.blood#L77-L109).
We removed one application copy. The kernel can still copy bytes.

A slow reader can now keep a replaced version alive through the write.
In the staged variant it keeps a per-response copy instead. The benchmark
has one initial PUT per process. End PSS measures proportional resident
memory, including allocator retention. It cannot tell us peak memory with
concurrent replacements, allocation counts or whether a write stalled.

## When does ownership matter?

A GET selects bytes `01 02`. The kernel accepts the head and `01`.
PUT replaces the value with `03 04`. Looking up the key again to
finish the send would produce `01 04`. The length would be correct.
The client would receive neither version.

[Snapshot.lean](Snapshot.lean) checks that example. For any finite
sequence of accepted prefixes and replacements, the bytes already
accepted followed by the bytes still owed equal the original head and
selected body. Completion therefore preserves the original bytes.
The model assumes a stable selection and the prefix contract from
[VectoredWrite.lean](../../../../../lean/VectoredWrite.lean). It cannot
establish that the compiled server retains or releases a reference,
or that a blocked connection will progress.

- [Replacement](replacement.py) checks old and fresh versions on reused
  sockets. [Lifetime](lifetime.py) follows HEAD and two 304 responses
  with exact GETs, then leaves a large reply unread and checks replacement
  from a new connection. Closing early does not force a server write error.
- The native tests in the patch close the **server's** write half before
  dispatch, leaving the request readable. They check one transport failure
  and the original reference count after return. A successful pipeline
  checks two owners during flush and one before each selection. These
  checks sample specific points. They do not cover every cancellation
  path or force a failure after a partial send.

Both Lean theorems checked with only `propext`. Changing PUT to overwrite
the remaining bytes broke the induction at that step. The Blood check,
lint and native build passed, as did 27 native tests. Changing
`send_binary` to ignore a failed paired write made the native test fail
at the outcome assertion. After restoring the error path all 27 passed.
The direct store also passed the Blood boundary runner with 16 Lean
histories and four TLC trailer-offer pairs. The full cross-language
suite was outside the space available on this host.

An early version passed `blood check` but failed the compiler's ownership
check while lowering a closure inside the exchange loop. A separate
`encode_binary` function scoped the borrow. The compiler also refused
a test assertion that could exit with a linear reference still held.
The test now releases the reference before signalling that failure.

Reviewer `progress_review` independently checked the Lean theorems,
patch order, report and socket tests from a fresh archive of d24160c5.
The binary matched the recorded digest. The reviewer did not rebuild
or repeat the timing run.

## Replay and rebuild

From the repository root, check both recordings and the proof.

```sh
m=bench.blood.profile.copy.snapshot
p=bench/blood/profile/copy/snapshot
python -B -m unittest "$m.test_direct"
python -B -m "$m.compare" --report "$p/trials.jsonl"
python -B -m "$m.compare" --report "$p/direct.jsonl"
lean -DwarningAsError=true "$p/Snapshot.lean"
```

For fresh trials use the [same Linux setup](../../#reproduce), including
the pinned `$nginx` and a private loopback namespace. Build in a temporary
copy. Only the two main files enter the direct build before timing.
The native test source is applied separately afterwards.

```sh
source env.sh
job=$(mktemp -d)
mkdir "$job/source"
git archive cfd5c6b0 | tar -xC "$job/source"
cp "$p/direct.patch" "$job/"
v=comparison/boundary/blood
python -m bench.blood.profile.build "$job/load"
(
  cd "$job/source"
  (cd "$v" && blood check && blood lint && blood build -o "$job/current")
  git apply --include="$v/main.blood" "$p/store.patch"
  (cd "$v" && blood check && blood lint && blood build -o "$job/staged")
  git apply --exclude=src/blood/lifetime_tests.blood "$job/direct.patch"
  (cd "$v" && blood check && blood lint && blood build -o "$job/direct")
  git apply --include=src/blood/lifetime_tests.blood "$job/direct.patch"
  (cd "$v" && python ../../../tools/netns.py blood test --engine native)
)
for build in current staged direct; do
  python tools/netns.py python -B -m "$m.replacement" --store "$job/$build"
  python tools/netns.py python -B -m "$m.lifetime" --store "$job/$build"
done
python tools/netns.py python -B -m "$m.compare" --baseline "$job/current" \
  --snapshot "$job/staged" --direct "$job/direct" --load "$job/load" \
  --nginx "$nginx" > "$job/direct.jsonl"
python -B -m "$m.compare" --report "$job/direct.jsonl"
```

To challenge the native test, change `if result is .Err(err) { fail err }`
to `if result is .Err(_) { return }` in `send_binary` and repeat the native
test command. The failed write must be reported as `TransportFailed`.

To challenge the proof, change the result of `History.put` from
`value owed sent` to `value value sent` in a disposable copy.
Now a replacement changes the outstanding bytes. The induction step for
`retained` must fail.
