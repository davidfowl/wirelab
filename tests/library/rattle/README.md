# When a successful read finishes too late

A handler pulls the next body bytes. The transport returns valid data exactly at the deadline. Can the handler see it? Our [local policy](../../../spec/TEARDOWN.md#can-the-correct-remaining-time-give-the-wrong-answer) says no. The socket can stay silent even if the handler already received the data.

## Reproduce the native check

From the repository root with the [native toolchain](../../../scripts/setup-toolchains.sh) installed, run

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python evidence/check-clock-bridge.py
python evidence/check-rattle-read.py
```

The [driver](../../../evidence/check-rattle-read.py) accepts an optional Bazel execution root as its first argument. The default follows `src/rattle/bazel-out`. To inspect both executables, add `--keep "$dir"` with a new directory path. Run `"$dir/original"` and `"$dir/stale"` to print the 45 observations for each. A build failure or a crash fails the experiment.

The driver audits the action graph and reuses the existing native dependencies. In a private copy it gives each reader a clock supplied by the test transport. It rebuilds the library and replaces the handler test entry point with [late_reads.rs](late_reads.rs). It runs the executable produced by Rattle's verdict step. The second build changes just the post-refill test from `self.budget.remaining() == 0` to `left == 0`, reusing the time left before the read.

## Which bytes are visible?

Each connection has two successful transport reads. The first contains the head and a prefix of the body. The second contains the rest and a complete `GET /next`. The clock begins at 17 ns. During the second read it advances by one second minus one nanosecond, exactly one second, or one second plus one nanosecond. The body limit is one second. The fixture checks both timeout arms and that the second has a full second remaining when it starts.

| Cut | End of first read | Start of second read | Data already visible to a streaming handler |
|---|---|---|---|
| fixed | Header terminator | `abcd` | None |
| fixed-last | `abc` | `d` | `abc` |
| chunk | Chunk size and CRLF | `abcd` | None |
| chunk-last | Chunk size, CRLF and `abc` | `d` | `abc` |
| trailer | Trailer section except its last LF | LF | `abcd` |

The five cuts, three completion times and three handler paths give 45 cases. Each output line records the path, cut, elapsed nanoseconds, ordered events, successful return and whether the server wrote anything. Uppercase letters denote events. Lowercase letters are the actual bytes read by the handler.

| Event | Meaning |
|---|---|
| B | The buffered handler received the whole body and expected trailers |
| S | The streaming handler started with empty request body and trailer fields |
| F | A pull or drain failed |
| E | The body is complete and trailers are available |
| N | The server dispatched the next request |

For example, `pull,chunk-last,1000000000,SabcF,false,false` means that the handler read three timely bytes and then failed. In the altered build the events become `SabcdF`. The next framing check still closes the connection without sending the attempted reply.

On success the fixture checks a 204 followed by a closing 200, in full and in order. Only the two 29-byte dates can vary. It checks printable bytes and the GMT suffix. Calendar validation is outside this test. On failure it requires silence, no successor, unchanged caller bytes on error, a failed retry for streaming handlers and no published trailers. A short successful read must preserve the rest of the destination.

## Why the altered build fails 22 cases

| Cases | Effect of the stale sample |
|---:|---|
| 15 timely | All three paths still complete and dispatch the successor |
| 18 late fixed or trailer | Both fixed cuts and the trailer cut now release the result and allow the successor, across all three paths and both late times |
| 4 late chunk pulls | Both chunk cuts expose late bytes before the next framing check catches expiry |
| 8 late chunk buffers or drains | The next framing check catches expiry before the application can observe the late bytes |

Both native builds can satisfy the [remaining-time contract](../../../src/rattle/clock/src/lib.rt). [Lean](../../../lean/ClockBridge.lean) compares its two possible inputs. Neither proof connects the sample selection to the production binary. The experiment exercises the public transport entry points in instrumented builds. It does not test OS timer precision, asynchronous cancellation, simultaneous connections or clean compiler bootstrap.

## Recorded run

The [447427d fixture and driver](https://github.com/davidfowl/http11/tree/447427d/tests/library/rattle) used the [recorded compiler](../../../evidence/native-clock.log) and an existing native dependency tree on Linux x86-64. The library and test executable were rebuilt for each row. These hashes identify the two verdicts used for replay.

| Sample controlling publication | Violations | Verdict SHA-256 |
|---|---:|---|
| After refill | 0/45 | `022be03e8e2cc0289498b1ce44580ac87e7e62a7cde9e3c584af437bfcb1344b` |
| Before refill | 22/45 | `5aa183deea425571f60b4108dce5441526672c0b21c767a1bb05263b33f3276a` |
