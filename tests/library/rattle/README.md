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

For example, `pull,chunk-last,1000000000,SabcF,false,false` means that the handler read three timely bytes and then failed. In the altered build the events become `SabcdEN`: the late bytes complete the body and the next request runs too.

On success the fixture checks a 204 followed by a closing 200, in full and in order. Only the two 29-byte dates can vary. It checks printable bytes and the GMT suffix. Calendar validation is outside this test. On failure it requires silence, no successor, unchanged caller bytes on error, a failed retry for streaming handlers and no published trailers. A short successful read must preserve the rest of the destination.

## Why the altered build fails 30 cases

| Cases | Effect of the stale sample |
|---:|---|
| 15 timely | All three paths still complete and dispatch the successor |
| 30 late | Every cut releases the result and allows the successor, across all three paths and both late times |

It was 22 while Rattle looked at the clock again for each line of framing, because the next line caught both chunk cuts. [Bytes at hand](../../../spec/TEARDOWN.md#can-the-correct-remaining-time-give-the-wrong-answer) are now taken without that look, so the check after the read stands alone.

Both native builds can satisfy the [remaining-time contract](../../../src/rattle/clock/src/lib.rt). [Lean](../../../lean/ClockBridge.lean) compares its two possible inputs. Neither proof connects the sample selection to the production binary. The experiment exercises the public transport entry points in instrumented builds. It does not test OS timer precision, asynchronous cancellation, simultaneous connections or clean compiler bootstrap.

## Recorded run

The [447427d fixture and driver](https://github.com/davidfowl/wirelab/tree/447427d/tests/library/rattle) used the [recorded compiler](../../../evidence/native-clock.log) and an existing native dependency tree on Linux x86-64. The library and test executable were rebuilt for each row. These hashes identify the two verdicts used for replay.

| Sample controlling publication | Violations | Verdict SHA-256 |
|---|---:|---|
| After refill | 0/45 | `022be03e8e2cc0289498b1ce44580ac87e7e62a7cde9e3c584af437bfcb1344b` |
| Before refill, with a check for each framing line as well | 22/45 | `5aa183deea425571f60b4108dce5441526672c0b21c767a1bb05263b33f3276a` |

## Which upload operation failed?

[Issue #111](https://github.com/davidfowl/wirelab/issues/111) started with one buffered upload that reported `TransportFailed` when we expected `BodyTimeout`. The client sent `ab` of a four-byte body and waited. The original run at 66de9e1 has no record of the operation, error number or remaining time. We cannot recover its cause.

After the native build above, run the [driver](../../../evidence/check-rattle-errors.py) on Linux. Choose a new directory for the pair of executables.

```sh
python evidence/check-rattle-errors.py --keep "$dir"
python evidence/check-rattle-errors.py --replay "$dir"
```

[The fixture](read_errors.rs) repeats that split in buffered mode, a handler read and a handler drain. The second timeout setup or second read fails with Linux `EAGAIN`, `EINTR`, `ETIMEDOUT` or `EIO`. For each error the same [local rule](../../../spec/TEARDOWN.md#is-a-socket-error-enough-to-identify-a-body-timeout) applies.

| Failed operation | 299,999,999 ns | 300,000,000 ns | 300,000,001 ns |
|---|---|---|---|
| Set socket timeout | TransportFailed | TransportFailed | TransportFailed |
| Read body | TransportFailed | BodyTimeout | BodyTimeout |

The private build records the operation, raw error, limit, elapsed time and remaining time in nanoseconds. A read uses the [reader's own decision sample](../../../src/rattle/src/phase.rs#L119-L148). A setup failure returns immediately in the library. Only the diagnostic build samples the clock then, for observation alone.

We keep the current interruption policy. The idle probe can retry before it has accepted a byte. The [body reader](../../../src/rattle/src/request_body.rs#L39-L61) can already have consumed part of a framing line. Retrying a failed body operation there could lose that prefix. A future low-level retry would have to preserve the framing state and original deadline. The fixture checks that failure is final, the server emits one outcome and the handler cannot turn a failed upload into a successful response or reuse the connection.

### Recorded failure checks

The [d0a211d driver and fixture](https://github.com/davidfowl/wirelab/tree/d0a211d/tests/library/rattle) used a previously audited build graph and existing native dependencies. Both library and test entry point were rebuilt on Linux x86-64. Both passed Rattle's theorem and verdict stages.

| Post-read deadline check | Wrong outcomes | Verdict SHA-256 |
|---|---:|---|
| Every read | 0/72 | `6d040f55255cd8e467ece67ad47d43f513f4a2d4261093166afd851724a59bae` |
| Successful reads only | 24/72 | `eb48c0f677479ee3c37c2310fa536da2f0a6f5b2734c02bc8acefa65b4ca892b` |

The altered reader missed every failed read at or after expiry. The first disagreement was a buffered read with error 11 at exactly 300 ms. The native clock proof still holds because the calculation of time remaining is unchanged. The test checks what the reader does with that value.

On replay, the original diagnostic build also ran two real loopback uploads. Linux returned error 11 from the read at 318,321,041 ns buffered and 312,333,396 ns streaming. Both reported `BodyTimeout`. The driver prints the first trace even on failure. These timings are observations on one host. Separately the uninstrumented adapter (`e5faba222e2c87736cd7e833f4e1202a9bd8e33655b1dd9d0b7f001c9c4d4341`) passed the 124 schedules in `tests.library.outcomes`.
