[Overload policy](../../../spec/OVERLOAD.md) / [#437](https://github.com/davidfowl/wirelab/issues/437)

# Do the three pressure decisions agree?

Start with two busy handlers and no free permits. On loss of telemetry
the controller reverts to fixed limits. May a third handler enter? The
[Vigil scenario](../../../spec/vigil/overload.vigil) says no. Its two
possible outcomes concern a later GET that races a CPU sample.

These programs exercise the decision in isolation. They have no sockets
or sampler. Passing says nothing about whether a host counts one cached
sample several times, notices expiration or keeps a reservation after
`100 Continue`. [The C# and Blood listener checks](live/) cover those questions separately.

## Run the comparison

From the root with the [project tools](../../../scripts/setup-toolchains.sh)
and Rust 2024 available, build Vigil first.

```sh
source env.sh
(cd vigil && blood build -o bin/vigil)
vigil/bin/vigil check --no-reduce spec/vigil/overload.vigil
vigil/bin/vigil mutants spec/vigil/overload.vigil
python -B tests/server/overload/check.py
```

The [driver](check.py) runs Lean with warnings as errors, checks an
independent recovery sequence and the same 16 steps from Vigil, then
builds the [C#](../../../src/csharp/Pressure.cs), [Blood](../../../src/blood/pressure.blood) and
[Rust](../../../src/rattle/src/pressure.rs) programs in temporary directories. This
default run uses rustc for compatibility. It runs in `verify.sh`.

A new implementation can read one independent transition per line.
All inputs are unsigned decimal integers separated by one space.

```text
low drain refuse required mode streak cpu memory
600 800 950 3 0 0 950 10
600 800 950 3 2 2 600 600
600 800 950 3 2 0 1001 0
600 800 950 0 0 0 0 0
```

Omit the header. Output one pair `mode streak` per input line, or
`invalid` for an invalid configuration or prior state. Open, Drain and
Refuse are 0, 1 and 2. Samples over 1,000 encode unavailable telemetry.
The four results above are `2 0`, `0 0`, `0 0` and `invalid`. The supplied
prior state makes each row independently replayable.

## Check native Rattle

The [target](rattle/BUILD.bazel) uses only Rattle's standard library.
Build two disposable modules using the same lock and toolchain as the
server. The layout below keeps the relative override in `MODULE.bazel`.
The second build must drain instead of refusing exactly at 950.

```sh
set -eu
source env.sh
box=$(mktemp -d "$root/scratch/pressure.XXXXXXXX")
for kind in ordinary changed; do
  mkdir "$box/$kind"
  cp src/rattle/{MODULE.bazel,MODULE.bazel.lock,.bazelversion} "$box/$kind/"
  cp tests/server/overload/rattle/{BUILD.bazel,*.rs} "$box/$kind/"
  if test "$kind" = changed; then
    sed -i 's/peak >= limits.refuse/peak > limits.refuse/' "$box/$kind/pressure.rs"
  fi
  (cd "$box/$kind" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :pressure)
  cmp "$box/$kind/bazel-bin/pressure" "$box/$kind/bazel-bin/pressure.verdict"
done
python -B tests/server/overload/check.py \
  --verdict "$box/ordinary/bazel-bin/pressure.verdict" \
  --changed-verdict "$box/changed/bazel-bin/pressure.verdict"
```

The driver runs the supplied programs and prints their hashes. Build
provenance is the caller's responsibility.

## What passed on 30 December 2026?

On Linux x86-64 with Lean 4.19.0, .NET SDK 11.0.101, Blood 0.0.19 and
rustc 1.100.1, each program including native Rattle matched 10,830 input
rows. There were 3,808 results for valid states and policies and 7,022
rejections of malformed states or configurations. The recovery sequence
repeats a few transitions. The cases exercise adjacent thresholds,
one-sample recovery, a streak of 65,534 and unavailable inputs.
All four deliberately altered programs returned `1 0` on the first
example. The unaltered programs returned `2 0`.

For the native run we replayed the Bodies, Theorem, Verdict and Publish
actions of Bazel 9.3.1's `aquery :pressure` with cached Rattle compiler
and standard library inputs. Both published binaries matched their
verdicts. This checks a standalone executable. It does not rebuild the
HTTP library or prove the executable equivalent to Lean.

| SHA-256 | Value |
|---|---|
| Compiler | `f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0` |
| Ordinary verdict | `9478c3f38769f7fc0a2c72961194e1445088388336edfb1852f123c3dfc1541e` |
| Changed verdict | `8f76b00c0707ffaf7c1b699e666609377e23571a5323e75ecc1dbb807e1455bd` |

Vigil explored 76 states without reduction, reached both race outcomes
and caught eight deliberate errors. It assumes one publisher, atomic
admission, two permits, seven GETs and finite work. Ticks order events.
They do not measure the scheduler or impose a sampling rate.
