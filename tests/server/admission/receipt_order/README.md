[Connection progress](../../../../spec/CONNECTIONS.md) / [#173](https://github.com/davidfowl/wirelab/issues/173)

# Had the client verified the reply when the server retired the connection?

**The same EOF can occur on either side of the verification marker.** Both one-slot clients already had the whole first reply in a buffer. A waiting connection made the server reclaim the slot. In one run the client had checked the reply. In the other it ran the check after the server logged send shutdown. Both follow-ups saw EOF.

The [first two controls](results) give these observations in milliseconds from the first GET attempt. All intervals are rounded.

| Control | Last receive | Verification marker | Server retirement | Next attempt |
|---|---:|---:|---:|---:|
| Verify immediately | 99.674–99.675 | 101.425 | 240.324–240.351 | 246.189 |
| Hold verification | 94.790–94.791 | 238.676 | 233.310–233.335 | 238.679 |

The [client](control.py) peeks into a buffered reader before introducing the waiter. It requires the last receive timestamp to stay unchanged through verification. This keeps a later read from supplying the timestamp. The [second capture](results/integration) reproduced both orders.

## Which events belong together?

The [private .NET probe](../busy_probe.py) logs the candidate just before the compare-exchange and its result immediately afterwards. The successful operation lies between the two timestamps. A later positive read can still preserve the connection under the [first-byte policy](../recheck). We also check the selected idle stamp, the cancelled read, both shutdowns, release and the absence of a later request read. The original 100-tick eligibility threshold applies.

The [Linux observer](../receive_stamps) bounds the last nonempty receive for the verified reply. It assumes a constant realtime offset from the shared monotonic clock. Matching uses the same run, client port, slot, request number, attempt and verification markers. A server write can complete after the client's kernel receives data. The attempt marker is taken before sendall. The verification marker follows response checks and timestamp bookkeeping. Neither gives the time that input reached the server.

[Lean](Order.lean) quantifies over every receipt and successful compare-exchange in their respective intervals. If the latest receipt precedes the earliest retirement and the latest retirement precedes verification, the packet came first and retirement came second. If the intervals overlap, the same observations can permit both orders. Even a shared endpoint rules out a guaranteed strict order. [Replay](report.py) applies the selected implication with its strict premises. Moving the candidate to the verification timestamp makes the claim of a strictly later decision fail in Lean. This checks interval arithmetic under the stated assumptions. The event recorder, peer matching, time sources and socket semantics are trusted.

## A known loss among 128 clients

In a [separate positive control](delayed.py), client 0 verified its first follow-up and waited for socket readability before attempting its second. The server retired that connection after 280 whole ticks. Readability alone would have been ambiguous. The [retained events](results/delayed.json) show the worker's shutdown and slot release and the client observed EOF.

| Event | Nanoseconds relative to next attempt |
|---|---:|
| Candidate | −2,483,300 |
| Successful retirement logged | −2,460,115 |
| Receive shutdown logged | −1,031,305 |
| Send shutdown logged | −74,542 |
| Next attempt | 0 |
| Marker after sendall | +46,211 |
| EOF observed | +80,332 |

This left 5,209 verified replies, one expected EOF and 38 unattempted requests. The 74,542 ns interval separates two software markers. FIN arrival remains unknown. The [test](test_order.py) changes the selected peer, attempt, request number, retirement result, clock, delay gate and order to check that contradictory records fail.

## Original workload

Each launch used 128 clients, 40 follow-ups each, 30 ms requested pauses after the immediate first follow-up and one waiter. Split writes send the next GET's first byte with the preceding request. The split attempt marker starts the suffix. Four launches per row, with write order reversed in alternating pairs. All 83,968 incumbent replies and all 16 waiter replies verified. **No natural loss occurred in these runs.** The [earlier 37 EOFs](../receive_stamps) and [sleep measurements](../sleep_return) came from other connections without these worker records. Their causes remain open in [#4](https://github.com/davidfowl/wirelab/issues/4).

| Capture | Writes | p99 pause / reply ms | Waiter total ms | Start to accept ms | Accept to verified ms | Client / server CPU ms | Allocated / peak RSS MB |
|---|---|---:|---:|---:|---:|---:|---:|
| [First](results/first.jsonl) | Whole | 104.9 / 45.8 | 1,082.1 | 1,080.6 | 0.93 | 1,130 / 941 | 9.28 / 47.26 |
| First | Split | 241.5 / 79.6 | 1,227.9 | 1,226.8 | 0.76 | 1,448 / 950 | 8.68 / 46.42 |
| [Integration](results/integration/first.jsonl) | Whole | 166.0 / 40.0 | 1,121.0 | 1,119.5 | 1.46 | 1,307 / 932 | 9.28 / 47.26 |
| Integration | Split | 107.6 / 47.8 | 1,216.1 | 1,215.6 | 0.59 | 1,425 / 902 | 8.68 / 46.82 |

Columns are separate medians of launch values. Start to accept includes client scheduling and connection establishment. Each launch also recorded a positive queue poll with all 128 slots occupied. The one-second admission target applies to idle slots. The observer changes timing. Server counters include logging, runtime and meter work. Peak RSS includes startup. These are measurements of a private instrumented build on shared CPUs.

## Reproduce

Linux x86-64, .NET SDK 11.0.101, Lean 4.19.0 and Python 3.12. The [first build](results/builds.json) used the sources at 097c225, the [integration build](results/integration/builds.json) at ca8a16a and the [delayed build](results/delayed-builds.json) used the same server sources. Each temporary build had different hashes. Run from the repository root.

```sh
source env.sh
pkg=tests.server.admission.receipt_order
python -m "$pkg.saved"
python -m unittest "$pkg.test_order"
work=$(mktemp -d)
python tools/netns.py python -m "$pkg.run" --keep "$work/busy" --cpus 2 4
python -m "$pkg.run" --replay "$work/busy"
python tools/netns.py python -m "$pkg.delayed" --keep "$work/late" --cpus 2 4
python -m "$pkg.delayed" --replay "$work/late"
```

Choose available CPUs. If namespaces are unavailable, coordinate exclusive use of port 18096 and omit the launcher. Both captures here used the shared port lock. Busy replay exits nonzero on losses or incomplete evidence. Delayed replay requires exactly the selected loss. Both raw busy replays agreed byte for byte with their repeats. The repository retains the control logs, the two selected socket histories for the deliberate loss and summaries for ordinary busy traffic. Keep the capture directories to replay every exchange.

Reviewer `observer_review` independently replayed both original controls and all eight original summaries at b1b07a3. At ca8a16a the reviewer also reproduced the delayed control, the 74,542 ns difference and four tests. This review used the saved data.
