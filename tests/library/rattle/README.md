# When a successful read finishes too late

A handler pulls the next body bytes. The transport returns valid data exactly at the deadline. Can the handler see it? Our [local policy](../../../spec/TEARDOWN.md#can-the-correct-remaining-time-give-the-wrong-answer) says no. The socket can stay silent even if the handler already received the data.

## What if the listener stops after a successful read?

[The probe](cancel_reads.rs) uses a real loopback connection and the
public shutdown handle. [A temporary gate](cancel_gate.rs) pauses the
worker after a successful body refill, before it samples cancellation.
The test calls stop, then either releases the worker during a ten-second
grace period or waits for actual cancellation with a ten-millisecond
grace period. The signal determines the order. Neither duration is a
production setting.

| Last refill | Earlier delivery | During grace | After cancellation |
|---|---|---|---|
| Fixed-length final byte | `abc` | Return `d` | Read fails, destination untouched |
| Final LF of the trailer section | `abcd` | EOF with `X-End: yes` | Read fails, no trailers |
| One-byte buffered body after 100 | None | Handler receives `d` | Handler never starts |

The peer offers a second GET with the suffix. Neither order may start
that GET. The handler even tries to return 200 after a failed pull. An
expired request must send no final response. The client can see EOF or a
reset. A second read after failure must also fail without copying data.

Run the [native driver](../../../evidence/check-rattle-read.py) after
the bootstrap below from a Linux host that supports private loopback.

```sh
python3 -B evidence/check-rattle-read.py --cancel
vigil/bin/vigil check spec/vigil/read_cancel.vigil
vigil/bin/vigil mutants spec/vigil/read_cancel.vigil
python3 -B -c 'from spec.vigil.check import read_cancel; read_cancel()'
```

The [instrumentation](cancel_reads.py) exists only in two temporary
builds. One omits the cancellation sample. The separate dispatch check
should still protect buffered requests. The two streaming cases must
distinguish the altered build from the ordinary one.

### Results on the successor

At [b2c45d07](https://github.com/davidfowl/wirelab/tree/b2c45d076d5247d165ebad39ee7044f0c7a1501f)
all six observations matched [the scenario](../../../spec/vigil/read_cancel.vigil).
The control delivered the final byte and trailers in the two cancelled
streaming cases. Both buffered observations still matched. Closing the
connection and blocking the next request failed to distinguish the builds.
Use the handoff to the handler as the observation point.

| Native observation | Matching schedules | Instrumented verdict SHA-256 |
|---|---:|---|
| [Listener](../../../spec/vigil/traces/read_cancel_listener.csv) | 6/6 | `9849652a83f7f5193f3190108bbcefe29bf25eed59234e46c86640f163d80a72` |
| [Sample omitted](../../../spec/vigil/traces/read_cancel_omitted.csv) | 4/6 | `11487190d9fe7a57e3990ca92f0e8ec52e14f69c04a7f28b3d0d5e64271376a9` |

Rows record the path, cancellation at release, prefix length, delivery,
trailer count, handler entry and successor entry. A successful trailer
read delivers EOF. For buffered requests delivery means handler entry.
[Vigil replay](../../../spec/vigil/check.py) checks both the properties
and the ordered marks. The marks summarize these controlled schedules.
They do not measure elapsed time.

We generated and audited a fresh Bazel action graph and reused native
dependencies and the pinned compiler on Linux x86-64. The first harness
with static synchronization objects failed to compile. The recorded
version gives each temporary listener its own gate. No gate is present
in the shipping library.

[Lean's publication rule](../../../lean/ReadPublication.lean) gives the
copy and rejection results assuming a guard with the stated semantics.
[The binary check](../../../evidence/check-refill.py) accepted the
deadline paths of the ordinary hello verdict and rejected the stale
sample. It checks the clock inside `Phase::input`. The new cancellation
branch after that call is exercised by native tests. Lean does not
extract that atomic load or prove that the runtime signals on time.
A new pull from bytes already authorized by an earlier read, cancellation
after the sample and caller-owned transports are outside this experiment.

### Regression checks on the same sources

* The ordinary handler adapter (SHA-256
  `9550ed5233f28fb144910a3554d4dced0eb37dcc8244e1f292b6a04b05b9a5bc`)
  reported 24/24 shutdown cases and restarts. The outer shell reported
  exit 1 with empty stderr, even on a zero-exit print control. We repeated
  only this check with direct process status capture. Exit 0, 24/24,
  empty stderr and the same executable hash. Run
  `python3 tools/netns.py python3 conformance/run.py shutdown -- src/rattle/bazel-bin/handler_checks --shutdown`.
* The 45 controlled deadline cases below gave zero violations on
  `c93154cc38aebf396375a5da8a3ced10d67b276507628dd1c500fa059788ff07`
  and the expected 30 on the stale-clock control
  `19571588229cd3a063ffb19acac783ef979a3ad26f45ea5dd9ecdfaa9f6c6e34`.
* Codex reviewer `cancel460_review` reproduced the Lean 4.19
  RequestEnd and ReadPublication checks and all 12 Vigil expectations
  in a separate copy. All four model mutations were detected. The review
  covered the server diff from 99df56f1 to b2c45d07 and the same scenario.
  The reviewer did not rerun the native programs.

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
