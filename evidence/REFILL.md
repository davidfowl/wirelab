# Which clock reading controls the return?

A read starts with one nanosecond left. The transport succeeds exactly at expiry. Our [local policy under RFC 9112 §9.5](../spec/TEARDOWN.md#can-the-correct-remaining-time-give-the-wrong-answer) requires the reader to report a timeout. The [Rattle contract](../src/rattle/clock/src/lib.rt) permits both observations. One nanosecond before the read and zero after it are both correct.

We followed the result of the second call through registers, stack slots and the branch in the **compiled server**. That last step matters. A reader can ask for the time twice and still use the first answer.

| Reader at the deadline | Before | After | Value tested | Result |
|---|---:|---:|---:|---|
| [Original](../src/rattle/src/phase.rs) | 1 | 0 | 0 | Timeout |
| Recompiled with `if left == 0` | 1 | No call | 1 | Success |
| Edited instruction reloads the old stack slot | 1 | 0 | 1 | Success |
| Edited branch reverses the decision | 1 | 0 | 0 | Success |

The last two rows are changes to decoded instructions only. For each altered reader, Lean requires both rejection of the trace set and a path to success compatible with those two clock readings. A compiler error or failed extraction fails the experiment.

## How the executable reaches Lean

1. The [driver](check-refill.py) audits the Bazel actions and rebuilds the library and `hello` twice with the same native dependencies. The original must match the published executable and its verdict byte for byte. Only the post-read condition changes in the other build. Both must pass Rattle's theorem and verdict stages.
2. Every read of a request goes through `Phase::input`, with a callback that takes the bytes. The [extractor](../verification/refill.py) finds both compiled bodies, one for the socket and one for any transport. It also lists each server function that reads a connection and stops if one is not such a callback. The drain after the last reply and an upgraded connection are the two exceptions. It then executes each body symbolically, forks on unknown comparisons and records which observation supplied each tested value. Both observations must use the phase's budget, and the callback must get the phase's own buffer.
3. For each original reader, the symbolic paths reduce to two distinct traces. The socket has 16 paths and the generic body 48. Lean requires both traces and disallows any others. These are branch combinations, some of which may be infeasible.

```text
observe 1 → 1 live → refill → observe 2 → 2 live    → return Ok
observe 1 → 1 live → refill → observe 2 → 2 expired → flag timeout and return Err
```

4. The extractor matches the instruction sequence in `Budget::remaining`. [Refill.saturates](../lean/Refill.lean) proves that its arithmetic model, including the carry into the high word, caps elapsed nanoseconds at 2⁶⁴ − 1. This prevents a long elapsed time from wrapping to a fresh budget. `Refill.contract` checks the result against the [translated postconditions](../verification/clock_contract.py).
5. [Refill.publish_iff](../lean/Refill.lean) relates the decision on every sample-compatible trace to [PhaseClock.remaining](../lean/PhaseClock.lean). This independent specification subtracts an arbitrary list of time intervals, expiring even on equality. Their sum must equal the elapsed time observed after the refill. The budget is a positive 64-bit nanosecond count. Seconds fit 64 bits and the fractional part is below one billion nanoseconds.

Changing the budget address or reversing the unsigned comparison in the arithmetic block stops extraction. This is a structural check. Even an equivalent change from `jb` to `jbe` would fail the exact match, although subtracting equal operands still yields zero.

## Can recording the first byte affect the deadline?

An idle connection that closes has no exchange to count. Reading a single
byte and then closing can be a rejection. The [observer](../src/rattle/src/outcomes.rs)
needs to tell those apart. Recording a nonempty read before the post-read
clock sample changed the instructions even though it left the deadline rule
alone. The original extractor stopped at a bitwise OR.

The [extractor](../verification/refill.py) treats the value of that flag as
unknown, like anything else it cannot follow. It still checks the destination
of each store. The phase permits single byte writes to its five flags, and writes of the [remembered timeout](#can-a-read-skip-setting-its-timeout). The
budget occupies bytes 16 through 39. A control that moves a timeout write to
byte 39 must fail extraction. The Lean theorem concerns publication after a
refill. It makes no claim about the outcome counters.

## Can a read skip setting its timeout?

Yes, when the socket already has the same one. The phase remembers the last
timeout the socket accepted, in the eight bytes from 64. The extractor
follows that value too, and stops unless each rule holds:

- The phase stores only zero, or the smaller of the time left and the
  patience, and the latter only after the call that sets it.
- Once that wait has been computed, a read needs the call first, or a
  comparison that found the remembered value equal.

Three controls break these rules: skipping without the comparison, storing
another value and storing before the call. The extractor relies on whoever
starts a phase to pass a true value or zero. The
[session](../src/rattle/src/lib.rs) does so, and
[a test](../tests/library/shared_replies.py) covers the same rule for writes.

## Reproduce

Use Linux x86-64, GNU binutils, Lean and the [native build tools](../scripts/setup-toolchains.sh). With the native dependencies available, run from the repository root.

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :hello :handler_checks)
dir=$(mktemp -d)
python evidence/check-refill.py --keep "$dir/pair"
cat "$dir/pair/NativeReader.lean"
python evidence/check-refill.py --replay "$dir/pair"
python evidence/check-rattle-read.py
```

Both drivers accept an existing Bazel execution root as their first argument. The default follows `src/rattle/bazel-out`. Replay regenerates the Lean input from saved binaries. It skips the build and cannot establish their origin. The last command runs a [separate instrumented experiment](../tests/library/rattle/README.md). The original passed 45 schedules. The stale version failed 22, including four where the replies alone hid the error.

Two rebuilds with existing dependencies produced the same binaries from [these server sources](https://github.com/davidfowl/wirelab/tree/81e37f5/src/rattle). [Clean bootstrap](https://github.com/davidfowl/wirelab/issues/14) remains separate.

| Artifact | SHA-256 |
|---|---|
| Native compiler | `f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0` |
| Published hello and original rebuild | `da5644db8dd407644fa2882c7b6dfc6bf8df985653a3643c8f499de18c67f734` |
| Stale rebuild | `bdf00d2390b17af90fe7c8abc00f25e660867cc9ad3b6d9686d8d1ff922a1f81` |

## What changed with exchange reporting?

Using the same pinned compiler and unchanged native dependencies, we replayed
the audited actions for [the server with counters](https://github.com/davidfowl/wirelab/tree/a1e9263/src/rattle)
and changed only the post-read test in the second build. Each published file
matched its verdict. The [updated inspector](https://github.com/davidfowl/wirelab/blob/12f3ce7/verification/refill.py)
also replayed the older pair above. Each reader in each build still produced
eight symbolic paths and two distinct traces. Lean accepted the original and
found a path permitting late publication in each altered reader. The compiler
kept the first sample in a different register in the altered socket reader,
so the inspector recognizes two precise flag updates.

| Server build | SHA-256 |
|---|---|
| With exchange reporting | `66471e2a04202f7d1d895f17978776baeb5a67202461d1a9197077e153a760da` |
| Same sources with stale guard | `fc6da0eea64d816fee5f550d72f3dea25b2583e13e24bff4359019d8c91d1e2a` |

A second build of the original was byte-identical. After merging the
[oversized chunk decision](https://github.com/davidfowl/wirelab/tree/3b00d15/src/rattle),
we checked both readers again in the new `hello` verdict
(`23b1b115e16051d2f1fbf7443fe19e23d219bfc23e4177911e6c98c62631c7f1`).
The negative control for this replay was the saved stale build above.

## Does the listener use the checked read?

The idle worker peeks before it reads a request line. A previous build
checked the time after reading and still mishandled EOF. The caller assumed
its next read would see the same result. A buffer retains successful bytes,
but it does not remember a transport error. The caller could silently try a
second read and dispatch another request.

**We retired this inspector.** It compared exact machine instructions, so
every compiler or listener change broke it, and it no longer matched the
code. The rule it checked is now covered by
[scripted reads with nine altered builds](../tests/library/README.md#why-did-the-next-get-have-no-reply),
one of which ignores the result, and by [native traces](../tests/library/head_timeline.py).
The rest of this section records what it found.

[The listener inspector](https://github.com/davidfowl/wirelab/blob/0855ab3/verification/head_refill.py) starts at each
outcome adapter callback and follows direct calls back to its worker.
The buffered and streaming sessions in [a5a258c](https://github.com/davidfowl/wirelab/tree/a5a258c/src/rattle)
both reached the same socket reader. The two request-line calls, including
the optional read after one empty line, use the same phase. The inspector
checks the compiled result guard between the idle wait and the line parser.
A redirected reader, a different phase argument and a reversed result guard
must each fail this structural check. An earlier native adapter
(`4f8ad5d930509a34fff15e45c66e6ca5bb9675189017eb961b24f5d303376bb8`)
failed because its caller ignored the result.

The shared reader yielded eight paths and two distinct traces. Lean
instantiated `Refill.publish_iff` for each mode. Reversing the post-read
decision in the decoded instructions admitted a late publication. The
successful-read theorem concerns the sampled deadline. The call-site
matching is a separate check that trusts the compiler's observed calling
convention. Neither proves all control flow, the operating system's timing,
the peer's identity or how the caller handles every failed read. See the
[scripted and native tests](../tests/library/README.md#why-did-the-next-get-have-no-reply).

## Can a short receive extend the head deadline?

[Issue #131](https://github.com/davidfowl/wirelab/issues/131) changes the first socket timeout for long waits. The first receive is capped at 100 ms. The head deadline stays where it was. The [Lean model](../lean/IdlePoll.lean) checks that any finite number of retries spends the original budget, given correct classification of errors and accurate elapsed times.

At [f2028de](https://github.com/davidfowl/wirelab/commit/f2028de), the caller can reach the same refill directly or through a readiness callback. The inspector checks the compiled cutoff, the guard before polling, the successful return, the timeout and error exits, and the clearing of the probe flag on retry. It cannot identify the indirect callee. [Live observations](../tests/library/IDLE-FIN.md#one-short-receive-before-poll) exercise that path separately.

The compiled phase uses byte 42 for the probe flag and moves the error to 43. The refill checker forbids stores to the flag on this layout. It recognizes the compiler's two forms of the timeout minimum, a call in the generic reader and a conditional move in the socket reader. Neither result can stand in for a clock sample. Both modes of the native handler at `4259cee002431a51` reached one socket reader. Its twelve paths still produced only the two expected traces.

We checked the native hello at `2d5cf8143c4231ee` and rebuilt it with the stale-clock change at `3bde20479c062258`. The first replay stopped on a new address calculation in the altered binary. That was a decoder failure. The [updated decoder](../verification/refill.py) requires the reader as the base and recognizes the exact four-instruction payload sequence. Lean then rejected both altered readers and witnessed publication with one nanosecond before the read and zero afterward. The builds used the pinned compiler and checked action graph with unchanged cached dependencies. These are claims about the observed code paths and the clock model, with the assumptions below.

## What still needs trust

- **Translation.** Lean checks the generated model. We trust GNU `nm`, `objdump`, the restricted Python interpreter, the mapping from the matched arithmetic block to Lean and the Rattle contract translator. The code generator and optimizer have no general correctness proof here. A different build needs a fresh extraction.
- **Runtime.** We assume the observed ABI and object layout, disjoint stack, reader and budget storage, preserved state across helper calls, a timeout setter at the indirect call and nonreturning panic and overflow paths. We assume the intended phase start and limit, a correct monotonic clock and the stated representation of `Instant::elapsed`.
- **Scope.** We model returning paths after a successful buffer call or nonnegative socket read. The buffer call may serve cached bytes. The specialized path that skips the socket read is outside this result, as are failed reads. Success means an `Ok` tag, possibly an empty slice at EOF. Timeout means an `Err` tag and the timeout flag. The theorem does not establish the slice address or length, the precise error, actual handler delivery, OS wake-up time, path reachability or progress.
