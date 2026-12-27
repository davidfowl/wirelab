# Does the store mutex explain the cost of a 64 KiB reply?

**The CPU result reversed. The memory result repeated.** With four senders,
moving the copy outside the lock used less server CPU in one of five pairs
in the first series and four of five in the second. With one sender the
result went from zero of five to five of five. Even without competing
requests, the same binaries could give opposite answers.

The prepared response finished **504–512 KiB lower in process PSS** than
the direct copy in all ten large-reply pairs. The host keeps an extra
immutable payload in prepared mode. Both timed series use
the same executable for the four immutable paths. End PSS includes
allocator retention. We cannot infer an allocation count, a per-worker
buffer lifetime or a memory bound from it.

For [#297](https://github.com/davidfowl/wirelab/issues/297), keep the
mutable store's ownership and ordering intact. Prepared responses are
worth considering for immutable content when memory matters. The measurements
give no reliable latency benefit. We [followed up](paired/) by switching modes
within one running host and measuring entry to the mutex callback.
We then [tested replacement in the mutable store](snapshot/). Its 64 KiB
p99 improved in four of six pairs, but small replies lost in five.

## Four senders, 64 KiB per reply

Each entry shows the median of five runs in the initial order / the median
of five with order reversed. P99 is the median of the five per-run p99s.
Runnable wait sums across threads. It excludes sleeping on a mutex or
socket. Full [replay](check.py) also reports user and kernel CPU, p50,
redials and the small-reply and one-sender controls.

| Mode | CPU µs/GET | Runnable wait µs/GET | p99 µs | GET/s | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Inside | 53.32 / 48.63 | 61.51 / 57.85 | 1,670 / 1,798 | 19,692 / 18,815 | 2,531 / 2,531 |
| Outside | 62.87 / 35.64 | 91.57 / 31.53 | 1,632 / 1,026 | 16,893 / 26,342 | 2,527 / 2,527 |
| Direct | 26.16 / 36.50 | 9.84 / 35.85 | 592 / 1,348 | 34,835 / 25,271 | 2,531 / 2,531 |
| Prepared | 38.15 / 32.82 | 41.45 / 24.66 | 1,222 / 1,130 | 24,321 / 26,524 | 2,019 / 2,019 |
| Mutable store | 46.34 / 63.78 | 60.03 / 88.09 | 1,559 / 1,890 | 21,071 / 17,775 | 2,551 / 2,547 |

With **3 B** the outside copy cost more CPU in four of five pairs in
each series. With **64 KiB**, even the apparent advantage of removing
the mutex entirely changed direction. The median paired direct/outside
CPU ratio moved from 0.40 to 1.30. Prepared/direct went from 1.51 to
0.82. Order and host conditions both changed, so the reversal alone
cannot identify a cause.

## What changes in one GET?

The [test host](blood/main.blood) holds the same immutable A–Z byte sequence
for its lifetime. The mutex protects a visibility flag that stays true.
Its four modes use the same endpoint selection. The store runs as a
separate control. No handler holds a lock across a socket write.

| Mode | Work that happens on each GET |
|---|---|
| Inside | Acquire the mutex, check visibility and copy the bytes into the response while holding the mutex. |
| Outside | Acquire the same mutex, read the flag and release it. Then copy the same bytes. |
| Direct | Copy the same bytes without consulting the flag. |
| Prepared | Borrow the response [registered at startup](../../../../src/blood/endpoints.blood#L71-L78). The handler would return 500 if called. |
| Store | Run the [mutable store](../../../../comparison/boundary/blood/main.blood#L55-L79) after a PUT. This also changes target conversion, field handling and map lookup. |

The first two modes test the length of the critical section. Outside
versus direct removes the flag check and mutex together. Prepared also
[skips handler dispatch](../../../../src/blood/application.blood#L621-L628).
Both prepared and direct still [validate and frame the response](../../../../src/blood/application.blood#L671-L709).
RFC 9112 §9.3.2 still requires ordered responses. A mutable application
cannot use the same shortcut unless the selected bytes stay alive and
unchanged through the last write. The immutable host exercises a different
contract from the mutable store.

## Controls and limits

- The [scale client](../../../scale/main.go) now expects a repeating
  ASCII alphabet so every mode, including prepared text, sends identical
  bytes. A [temporary build](build.py) preserves status, length, framing
  and byte checks and the [completion barrier](../build.py). Timed
  windows include 398–402 reconnects per small batch and 198–201 per
  large batch. Per-request latency runs from selecting the socket through checking the response. See the [CPU brackets and
  task accounting](../#what-we-measured).
- Each [round](run.py) launches a fresh process per cell, eight workers,
  512 slots and four open sockets. Four senders check 40,000 small or
  20,000 large replies after 20,000 or 5,000 warmup GETs. The one-sender
  control rotates among the same four sockets. It removes competing
  requests during the copy. Worker scheduling and kernel costs remain.
- Each mode occupies every launch position once per size over five rounds.
  We [repeated](reverse.jsonl) the [initial series](results.jsonl) with
  the same binaries and reversed the mode order within each cell and
  the two sizes within each round. The one-sender pair always comes last.
  [Replay](check.py) matches the binary hashes, checks each order and
  computes ratios within a round. A median ratio can differ from a ratio
  of medians. These are short trials on a shared host. No speed threshold
  is inferred from five pairs.
- [Pipeline checks](smoke.py) send two requests before reading the first
  response, check both bodies and require EOF. The Go control changes
  just the final byte in a fresh store. The instrumented client
  must reject that body after accepting the reference. Our first control
  sent both input markers together and failed on the good body because
  the first buffered read could consume both. The check now waits for
  each client marker before writing the corresponding line. Structural replay
  cannot tell whether a compiler moved work across a mutex.

## Reproduce

Use the [same Linux tools, CPU assignment and private loopback](../#reproduce).
We measured the two-member benchmark build with the earlier full-workspace
store at 0ee516b5. The listener sources and store matched b15d1160.
The full-workspace benchmark build had a different digest. Check that
build separately from the timed runs.

```sh
source env.sh
python -B -m unittest bench.blood.profile.copy.test_copy
python -B -m bench.blood.profile.copy.check

job=$(mktemp -d)
pkg=bench/blood/profile/copy/blood
mkdir -p "$job/mini"
cp --parents src/blood/*.blood "$pkg"/*.blood "$job/mini"
echo "Workspace { members: [\"src/blood\", \"$pkg\"] }" > "$job/mini/workspace.blood"
(cd "$job/mini/$pkg" && blood check && blood build -o "$job/reply")
(cd comparison/boundary/blood && blood check && blood lint && blood build -o "$job/store")
(cd "$pkg" && blood check && blood lint && blood build -o "$job/full-reply")
python -B -m bench.blood.profile.copy.build "$job/load"
python tools/netns.py python -B -m bench.blood.profile.copy.smoke \
    --reply "$job/full-reply" --store "$job/store" --load "$job/load"
copy_trial() {
  python tools/netns.py python -B -m bench.blood.profile.copy.run \
      --reply "$job/reply" --store "$job/store" --load "$job/load" "$@"
}
copy_trial > "$job/results.jsonl"
copy_trial --reverse > "$job/reverse.jsonl"
python -B -m bench.blood.profile.copy.check "$job"
```
