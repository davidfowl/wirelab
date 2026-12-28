# Can a Rattle worker reuse the last Date?

[RFC 9110 §5.6.7](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.7)
requires IMF-fixdate when sending an HTTP date. [§6.6.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.6.1)
calls for the best available approximation of generation time. Preserve
the original 29 bytes from the same clock sample. Read the clock
at every response. Reuse only when the sampled whole UTC second
equals the last successful second on this worker. Rebuild the status
line every time. On rollback, render the earlier value. Keep failure
for an unavailable or unrepresentable sample.

Compare two disposable builds on 9b7fcb98 with [#382](../follow/)
and #257. Keep the default reader, admission checks and work bounds.
The C# [date cache trial](../../dotnet/date/) found no gain. Rattle's
original formatter computes the calendar and allocates a temporary
String. Test whether skipping that work saves CPU on repeated GETs.

## What actually runs

[cache.patch](cache.patch) creates one empty stack entry inside the
`run` closure for each ordinary server worker. A visit borrows that
entry via its temporary `room::Slot`. The worker uses its own entry
even when helping another room. The idle socket carries no Date
state. The value is an optional pair of a u64 and 29 bytes in a
`Cell`. The two calls to `Response::envelope` can use it. Unrelated
date generation such as direct error replies, standalone transports
and the graceful worker path still uses the original function.

`date::cached` checks the clock first. `rendered` copies a hit or uses
the original formatter on a miss. A failed conversion leaves the old
entry intact. Subsequent samples must still match that entry exactly
for reuse. Response allocation, byte validation, status formatting,
deadlines, and the handler remain on the measured path.

The first export command used the wrong Git working directory and
stopped before compilation. After fixing that, [rejected.patch](rejected.patch)
passed a compatibility probe but failed the native Contracts stage.
The pinned codegen interfaces do not describe
`std::thread::local_key::LocalKey`. Only the explicit worker
entry went on to native measurement. No compiler or contract changes.

[compat.py](compat.py) uses the actual patched date module under rustc
with an injected clock and a formatter call counter. It checks repeat
statuses, the epoch, leap day rollover, rollback, pre-epoch, the year
9999 boundary, overflow and eight separate worker entries. It catches
reuse of a future or stale date, forced reformatting and a false cold
hit at second zero. This exercises cache decisions outside native Rattle.

[Date.lean](Date.lean) proves equivalence to uncached sampling for
any finite history from a valid entry. It assumes a pure formatter
and models representable output by its string. [Date.tla](Date.tla)
checks all interleavings of two fixed five-sample histories at lookup
granularity. TLC found 36 distinct states. Returning a future or
invalid cached date and updating the other worker's entry break the
invariants. These models assume one caller at a time per worker.
They do not verify the Gregorian calendar, system clock or generated
machine code.

[Vigil](../../../vigil/models/rattle_date.vigil) model checked a
single lookup with a supplied valid or invalid sample and an empty
or warm entry. Six positive cases and five expected failures cover
the key, clock access, error handling and formatter count. The
one-step model abstracts the bytes as seconds 0, 1 and 2. No
scheduling assumption or elapsed-time guarantee is needed for
this lookup. Native lookup marks below are checked independently of Vigil.

## What did we learn?

The native wire checks establish field shape and freshness over the
sampled intervals. They cannot establish reuse. In a deliberate blind
spot check from `scale_driver`, substituting the plain wire samples
for the cached samples still passes. The formatter call counter
catches that kind of redundant work **inside** `date::cached`.
A caller bypassing the cache would need a separate observation.
The [wire capture](wire.jsonl) covers 16 persistent sockets per
build, two statuses per socket and three whole UTC seconds. All 192
responses had a single matching IMF-fixdate field between client send
and completion. This assumes a shared clock without jumps in the
observed intervals. On the candidate, [helper tracing](terminal.json)
saw 34 returns to idle and 28 exits across 512 checked replies.

[Admission](admission.jsonl) passed 14 of 14 cases. Each case kept
512 reuses. Four rooms with eight total workers closed the exact
required oldest ranks at 0, 1, 8 and 65 arrivals. The one-room
delayed worker checks at 0, 350 and 10,000 ms retained the existing
claim, expiry and refund checks. The 10,000 ms worker was still
absent at observation. All newcomers met the one-second deadline.

| Build | Arrivals | Last send ms | Max after send ms | Max from connect ms | Server CPU ms | CPU µs/arrival | PSS KiB before → after |
|---|---:|---:|---:|---:|---:|---:|---:|
| plain | 1 | 0.905 | 153.963 | 154.263 | 2.127 | 2127.229 | 2108 → 2124 |
| cached | 1 | 0.407 | 150.926 | 151.315 | 0.899 | 899.088 | 2116 → 2132 |
| plain | 8 | 1.469 | 205.702 | 205.919 | 4.116 | 514.504 | 2112 → 2160 |
| cached | 8 | 9.997 | 184.767 | 191.151 | 32.209 | 4026.126 | 2116 → 2152 |
| plain | 65 | 9.906 | 389.562 | 389.677 | 17.645 | 271.466 | 2108 → 2232 |
| cached | 65 | 9.382 | 387.837 | 387.854 | 19.065 | 293.314 | 2116 → 2236 |

The client initiates connections serially. Last send is relative to
the burst start. The other maxima are measured for each newcomer
and may come from different sockets. The server CPU interval covers
the entire burst through verification of the last reply. It includes
other worker activity. PSS is sampled before the burst and again
after settling, before reuse. It cannot isolate the cache's footprint.
At eight arrivals the candidate used 32.2 ms of server CPU and the
last send took 10.0 ms. The corresponding control took 4.1 and
1.5 ms. These single observations include admission, draining and
scheduling. They give no estimate of CPU saved on repeated GETs.

Keep this branch experimental. The paired concentrated, spread and
all-active comparisons with pinned Hyper are pending approval.
No throughput comparison ran, and there is no throughput verdict. The
unmodified [#383 workload](../lazy_reader/) and its previous misses
remain available. `trial.py` and `steady.py` define the intended
rotations with a matched plain build, an independent reverse order
and the original validation thresholds. In the skew rotation, the
historical #382 follow build is an additional reference. Both new
builds include #257. Trials should retain dispatch, exchange, CPU
and memory separately.

The pinned source review in the [C# trial](../../dotnet/date/)
informed this choice. Kestrel's
[publication](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/DateHeaderValueManager.cs#L32-L59)
and [tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/DateHeaderValueManagerTests.cs#L22-L100)
tie updates to a heartbeat. We chose to preserve a fresh sample
on every response, including a freshly rolled back time. No upstream
tests were run here.

The independent `root` rebuild used a separate export and the same
audited native actions. It matched the cached executable and verdict.
`scale_driver` replayed 93da08dc offline in a clean sparse checkout,
including the 14 admission captures, header and terminal checks,
seven local tests, Lean, TLC and all four compatibility mutants.

## Did a worker actually take the hit path?

A [diagnostic-only patch](diagnostic.patch) writes one line to
stderr immediately before the cache-hit return or after publishing
a fresh rendering. It reports the sampled UTC second. We checked
the same 96 responses again on this separate native executable.
The [trace](diagnostic.json) recorded **73 hits and 23 misses**.
The three seconds had 24/8, 25/7 and 24/8 hits/misses. Each
response's single Date matched the second reported by its branch.

[diagnostic.py](diagnostic.py) runs one request at a time. Once the
response is complete it records the byte count in the stderr file
before allowing the next request. Replay requires exactly one new
line per response and no extra lines. With eight workers, a fresh
store and no clock reversals, each worker can miss at most once
per second. The first mark of a second must be a miss. We require
evidence of reuse. A clock reversal invalidates this specific
diagnostic assumption. The implementation still handles rollbacks
as tested by the injected clock.

Removing one caller's mark while leaving its headers intact passes
wire validation and fails branch validation. Other controls catch
a cold hit, a wrong second, duplicate marks, forced misses and
substitution of the ordinary build pin. The marks identify the
branch on the instrumented executable only. They carry no worker
ID and cannot establish per-worker ownership. Logging affects
scheduling. The hit fraction is specific to this small fixture,
and no rate estimate follows from it. Neither clock sampling nor
cache decisions in the uninstrumented binary were traced.

## Reproduce

Use a Git checkout containing cf5c3db3 and 9b7fcb98. From the repo
root, create three independent export directories below an empty `$BUILD`.
Assemble each store there. The temporary #382 patch series applies to
its original base with zero fuzz. A three-way merge carries it to #257
on the two files changed on both sides. Any conflict stops the build.

```bash
b=bench/rattle/date
m=bench.rattle.date
for arm in plain cached diagnostic; do
  src="$BUILD/$arm"
  mkdir "$src"
  git archive 9b7fcb98 src/rattle | tar -xC "$src"
  flags=()
  if [ "$arm" != plain ]; then flags=(--cached); fi
  python -B -m "$m.assemble" "$src" "${flags[@]}"
  if [ "$arm" = diagnostic ]; then
    patch -p1 --fuzz=0 -d "$src" < "$b/diagnostic.patch"
  fi
  (cd "$src/src/rattle" && bazel build --lockfile_mode=error :store)
done
```

The recorded builds replayed the audited Bazel graph a89a22ce with
Rattle 3237c149 and compiler f33002fb. Fresh native actions checked
the library through typing and the store through verdict and publish.
The published binary matched its verdict byte for byte for all three builds.
The plain digest begins a4b8db86 and cached begins d32347a6.
The diagnostic digest begins b6c96e2e. A patch context count
correction failed a separate zero-fuzz replay. Regenerating the
patch with symmetric context produced the exact same date.rs
as the native diagnostic build (SHA-256 begins 1a78c1ff).
Each capture checks the executable and verdict before and after.
Keep each executable as `$BIN/$arm` and its verdict as
`$BIN/$arm.verdict` for the checks below. Use Linux with
procfs access and fresh destinations. On our host one shared lock serialized timings and builds.

```bash
taskset -c 0-3 python -B -m "$m.trial" terminal terminal.json --capture "$BIN"
taskset -c 0,1 python -B -m "$m.trial" admission admission.jsonl --capture "$BIN"
taskset -c 0-3 python -B -m "$m.wire" wire.jsonl --capture "$BIN"
taskset -c 0-3 python -B -m "$m.diagnostic" diagnostic.json --capture "$BIN"
```

Replay with the pinned TLC jar in `TLC_JAR`, Lean and Blood on
the path. Include the prior lazy_reader evidence for the negative tests.

```bash
python -B -m "$m.trial" terminal "$b/terminal.json"
python -B -m "$m.trial" admission "$b/admission.jsonl"
python -B -m "$m.wire" "$b/wire.jsonl"
python -B -m "$m.diagnostic" "$b/diagnostic.json"
RUSTUP_TOOLCHAIN=nightly-2026-08-15 python -B -m "$m.compat"
python -B -m unittest "$m.test_date" bench.rattle.lazy_reader.test_lazy bench.rattle.follow.test_follow bench.rattle.two_neighbors.test_neighbors \
  bench.rattle.local_probe.test_local bench.rattle.ready_probe.test_probe \
  bench.scale.rattle_ready_helper.test_helper bench.scale.rattle_active_skew.test_skew \
  bench.scale.active.test_active bench.scale.rattle_claim_expiry.test_claim
lean -DwarningAsError=true "$b/Date.lean"
python -B -m "$m.model"
python3 -B -m scripts.ci.control_text origin/main
scripts/ci/vigil.sh
```
