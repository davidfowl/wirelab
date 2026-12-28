# Which Blood binary passed?

Two executables for the same HTTP server had different SHA-256 digests. Both sent the expected bytes in all 17 Early Hints exchanges. All 46 exported LLVM modules matched by filename and content. **The same proof input can accompany different executables.**

[How the compiler chooses a store](../README.md#which-blood-program-did-we-check) • [Early Hints contract](../../spec/EARLY-HINTS.md) • [Original observation](https://github.com/davidfowl/wirelab/issues/63)

The [three-language server check](../server_build/) covers the public
example, the library checks and the store under the `verify.sh` build
sequence. This experiment separately checks the Early Hints host and its IR.

## Repeat the check

Use Linux x86-64 with the [project tools](../../scripts/setup-toolchains.sh), Python 3.11 or newer, Git and tar. From the checkout root run

```sh
source env.sh
python -u evidence/blood_build/check.py --contrast
```

The [runner](check.py) reads **committed HEAD** once, including the socket tests, the IR reader and the Lean files. Uncommitted edits are excluded. Each application gets two new working directories. The toolchain and installed packages are shared. To run one application, use `check.py hello` or `check.py --contrast hints`.

The candidate sequence for these two programs starts with an empty per-application store. Run `blood check`, then `blood lint`, then `blood build --release -o NAME` in the package directory. The order is part of the input. Running check after an earlier direct build can leave the private history in use. A fresh source archive excludes local stores without deleting anything in the checkout.

| What the runner checks | What would fail |
|---|---|
| Same command sequence in two locations | Different executable digests, different exported module sets or contents, or an unexpected compiler store |
| Public [example](../../examples/blood) on loopback | A [consumer](../../tests/library/consumers.py) sees the wrong response, including across 65 two-write schedules with a successor |
| [Early Hints host](../../tests/server/hints/blood) on loopback | A missing, extra or out-of-order HTTP response, a bad boundary or an unexpected close in the [17 exchanges](../../tests/server/hints/run.py) |
| [Lean check](../../tests/server/hints/ir.py) on each saved hints export | The extractor cannot recognize the admission branch, the branch disagrees with the specification or either changed decision satisfies it |

### Change one input

With `--contrast`, the second hints build sets aside the store after checking and linting. It builds and tests once with an empty store, then restores the checked store and repeats in the same directory. The runner inspects the following markers **before** exporting IR.

| Build | Marker under `.blood/store-main/k2-cache/` |
|---|---|
| Direct build from an empty store | `build/cursor/HEAD` |
| Build with checked workspace | `selected-build/HEAD`, or the one above |

The comparison between histories is diagnostic. Matching digests across histories would be welcome. A mismatch **within** the prescribed sequence fails the run. The markers are internal to 0.0.19 and require review when upgrading Blood.

### Since 28 December 2026

At `aac2beea` the compiler no longer borrows the checked history for these two
programs. A build after `check` and `lint` uses its private store and gives the
same `hello` executable as a first build from an empty one. The change came
with the library source, not the compiler or the workspace file. We did not
find out which part of the source causes it.
The runner therefore accepts either store, but both clean trees must use the
same one ([#363](https://github.com/davidfowl/wirelab/issues/363)).

## Recorded run

[Source and runner at 969d01a](https://github.com/davidfowl/wirelab/tree/969d01a) on Linux x86-64, Blood 0.0.19 (image `5e13f0cd`, store vintage `c0ae8ad1`), Debian Clang 19.1.7 and Lean 4.19.0. The Blood executable had SHA-256 `64eca06fd298496edcc7b99600f6f7dbee20939b64cfa46b2c255155e76c573d`. The compiler’s export manifest selected `x86-64-v3` and `-O3`.

| Executable | Bytes | SHA-256 |
|---|---:|---|
| Example, both checked builds | 499472 | `41e6f06c34266f90af8061f222b2494f2ce4e507ccb7bc643955e9ac5c4d2878` |
| Hints, both checked builds | 505720 | `8533592f05e7437afecf169f1a5e1247067a57400317ffad6eb41dec9f48d342` |
| Hints, empty store control | 506616 | `a31988a7608c88ff968cf2409ad1f6b788cd5ec9cc9354e272194e97e3cf8975` |

In the [earlier comparison](https://github.com/davidfowl/wirelab/issues/63), GNU `size` also reported a 3,200-byte difference in its BSS total. `readelf -SW` located it in `.relro_padding`. The `.bss` and `.tbss` section sizes matched. This comparison cannot establish a memory saving.

### What if we lose a module?

A reviewer took two saved exports and replayed the checker from a separate archive of 969d01a. Removing the definition of `send_hints` failed the check. Removing the entire entry module passed. The guard was still there and Lean still had a true statement to prove.

[The revised reader at 14e7001](https://github.com/davidfowl/wirelab/blob/14e7001/tests/server/hints/ir.py) checks the manifest schema, program name, file list, byte lengths and presence of one native entry point before extraction. The contrast run withholds the entry module after the normal check and requires rejection for the missing file. The reviewer also deleted the corresponding manifest row. The separate entry point check rejected that export. Changing just the manifest digest passed. The reader trusts the compiler's manifest and does not verify those digest fields or check reachability from the entry point. The independent SHA-256 comparison covers the bytes across repeated builds.

The digests describe one machine and installed toolchain. Future sources can produce new digests. Exporting IR is a separate compiler invocation. Lean checks the next-hint decision with explicit assumptions about counters and encoding. It does not establish equality between the exported program and the optimized executable. Every shipped adapter, its dependencies and independent builds on another machine still need qualification under [#11](https://github.com/davidfowl/wirelab/issues/11).
