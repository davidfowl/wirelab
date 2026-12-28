# Can a partial line stay in the input buffer?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Earlier growth experiment](../scratch/native/) · [Commands](commands.md)

**Keep the shipping reader.** This candidate saved process memory and
server CPU when clients paused mid-field. Unlike the earlier smaller
rental, it kept those savings at byte 257. Ordinary prompt requests
missed the memory target. A separate echo test found an extra copy
when a near-window-sized body arrived with the rest of the fields.

## What changed at 1,000 sockets?

We paused after every prefix for at least 200 ms and sampled Linux
proportional set size (PSS) with all 1,000 peers connected. Each peer
got its first 1 KiB response, finished the partial GET, then got a third
response on the same socket. **108,000 replies** passed on 36 ordinary
Native AOT hosts. Each workload used all six permutations of stock,
window and a repeat of the same stock executable.

| Last bytes sent | Stock MiB | Window MiB | Repeat MiB | Paired change | Below both |
| --- | ---: | ---: | ---: | ---: | ---: |
| Between GETs | 8.19 | 8.19 | 8.22 | −0.22% | 1/6 |
| G | 20.47 | 16.11 | 20.93 | −22.25% | 6/6 |
| Through byte 256 of X | 21.16 | 16.45 | 21.59 | −23.18% | 6/6 |
| Through byte 257 of X | 21.27 | 16.45 | 21.70 | −23.55% | 6/6 |
| Through byte 257 of X, one `sendall`, fresh hosts | 25.42 | 16.54 | 25.28 | −35.75% | 6/6 |

The [stepped](paused.jsonl) and [direct](followup.jsonl) clients
withhold CRLF. Width includes `X:`. TCP may coalesce writes. We know
the bytes offered and the number of sockets, not exactly where the
server was parked. Cells are medians of six launches. Paired change is
the median of the candidate's change from the mean of both controls
in each round.

For the two follow-up GETs combined, server CPU per peer was
77.31 / 57.26 / 83.96 µs in the stepped workload (−31.28% paired),
and 68.05 / 51.31 / 72.61 µs in the direct workload (−28.58%).
That window includes the pauses. Eight separate diagnostic launches
verified another 24,000 replies. Managed allocation from the warm
pause to the stepped 257-byte pause fell from 16.44–16.45 MiB to
8.34–8.35 MiB. The direct readings were 16.07–16.09 and 8.16–8.18 MiB.

## Did it improve ordinary GETs?

The [paced comparison](trials.jsonl) used 1,000 senders and 1,024 slots.
Each fresh server handled 96 waves spaced 50 ms apart, plus one warmup
and one final reuse GET per peer. The 18 ordinary and four diagnostic
launches verified **2,156,000 replies**. No throttled periods were
recorded in the group windows.

| Build | Server / client CPU µs per paced GET | End PSS MiB | GET/s | p99 dispatch / exchange / scheduled ms | Late waves |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stock | 12.26 / 17.07 | 15.75 | 20,140.5 | 34.49 / 29.79 / 103.25 | 25/576 |
| Window | 11.95 / 16.74 | 15.77 | 20,130.5 | 29.48 / 23.41 / 90.70 | 17/576 |
| Repeat | 11.03 / 14.84 | 15.19 | 20,145.5 | 18.87 / 28.29 / 48.14 | 13/576 |

The paired median CPU change was −1.74%, passing the no-increase
criterion. It ranged from −8.59% to **+31.67%**. End PSS rose 1.58%
and beat both controls in only one round. The target requires six.
CPU including setup passed (−1.85%) and PSS after drain failed
(+1.57%, zero rounds below both). Diagnostic allocation was
409.79–410.71 B/GET on stock and 410.07–410.40 on window.

The rates are paced. Each latency column is a median of launch p99s.
Exchange starts at the request write. Scheduled latency includes late
release and client dispatch. Nine of the window build's 17 late waves
finished within 50 ms of actual release. Lean and Python agreed on
all 2,112 wave decisions and both pairs of gates. The spread between
stock launches makes a speed ranking unjustified.

## Where the bytes live

After the first bytes of a line, stock keeps the input array and rents
an 8 KiB array for the saved line. Trying a 256-byte first rental saved
memory until the field grew. Our [private server build](edit.py)
instead moves the checked content to the front of the receive buffer.
It skips the copy when the content is already there. No API change.

```text
Before a refill       | saved prefix |       free space        |
                      0             count                    8192
After a refill        | saved prefix | unread bytes |   free   |
                                    pos            end
```

When part of the previous request occupied the front, a run can overlap
its destination. Span.CopyTo preserves the source bytes. The saved
prefix never extends past the cursor. The reader only refills when no
unread bytes remain. It then offers exactly the remaining window, never
an empty destination. A zero result from that positive read is EOF. The
earlier zero-byte idle readiness path is unchanged.

The C# client also uses Wire. The server selects compaction once per
line only during an active exchange with server settings. Other paths
use the original split-line rental. A previously rented line array stays
the owner until release. At exactly 8,192 content bytes a new read
might still be needed for CRLF. We move the entire prefix to a separate
lease before the ordinary refill. Keeping that lease across a split CR
and LF also preserves the prefix used for overlong request status.

### Why this boundary?

[Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1Connection.cs#L250-L279)
limits the sequence handed to its start-line parser. Its
[split-input test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpParserTests.cs#L666-L679)
leaves an unfinished line unconsumed. We keep the checked prefix and
an explicit cursor. Kestrel's [length tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/MaxRequestLineSizeTests.cs#L16-L81)
include CRLF in the limit. WireLab counts the content separately.
That local choice is why stopping after exactly 8,192 content bytes
must still permit the terminator. We read these sources and ran
WireLab's own [limit and retention tests](../../../../../../../../tests/library/csharp/RequestLineChecks.cs).

## What did we check?

* The [lease audit](leases.py) checked all field widths 2–8,192 with
  three read layouts, including reuse of each connection. Across 49,146
  GETs per build, both returned all 24,573 input leases. Stock rented
  16,384 saved-line arrays. The candidate rented three, one per layout
  at the maximum width. A missing clear request failed at the first
  8,192-byte field. The tracker always clears returned arrays.
* [Consumer tests](check.py) used the measured compiler input DLLs.
  Both passed request-line, chunk-line, field-name, vector boundary,
  request deadline, read publication, retirement, cancellation,
  body lifetime, parked-read and concurrent progress checks. Reducing
  admission to four slots failed the 16-handler check as expected.
  The pinned test project emitted nullable annotation warnings
  (CS8632) during the build.
* Both Native AOT hosts passed 535 EOF cases and 45 field/reuse GETs
  each. All 12 replies in the [borrowed echo test](borrowed/) matched.
  The narrower read can introduce another body copy. With 32 bytes
  retained the candidate borrowed the 8,154-byte body but had to stage
  8,155 bytes. Stock borrowed both. The successor GET still ran after
  the suspended echo.

## Proof boundary

[Window.lean](Window.lean) models overlapping transfers, a skipped
self-copy, single-byte appends, positive refills and the full-window
fallback. A negative example loses a saved byte on a refill at zero.
[Relation.lean](Relation.lean) relates the physical prefix in wire order
and the unread suffix to [SplitLine](../../../../../../../../lean/SplitLine.lean),
whose logical content is in reverse order. These are local transitions.
The two servers can receive different numbers of bytes per read.

The ordinary listing gate still rejects the altered ReadMore. The
[separate comparison](reader.py) retains all 176 stock instructions,
checks local-slot renumbering and relocated edges, and checks 101 new
instructions in eight insertions. It distinguishes branch targets
before an inserted guard from jumps past the guard. [Controls](test_reader.py)
perturb jump targets, the destination, counts, capacity and owner
selection. The [replay](bridge.py) extracts the limit, spill size,
window threshold and head inputs from the DLL used by Native AOT.

The decoder, PDB names, Python matcher, correspondence to modeled
operations, exclusive ownership, valid cursor bounds, positive read
contract, cleared leases, span operations and runtime remain trusted.
The model does not prove cancellation, admission or the emitted machine
code. The general idle-retention misses from the [original study](../)
remain open.

### Independent replay

`async_inspect_review` ran the report in a fresh archive of
[2627dafe](https://github.com/davidfowl/wirelab/commit/2627dafe)
and separately recomputed the medians and decisions from the three
datasets. The totals, orderings and outcomes agreed. This replay used
the recorded launch summaries. It did not rebuild the binaries or
reconstruct individual request latencies.
