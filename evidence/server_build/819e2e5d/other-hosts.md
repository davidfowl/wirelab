[Server RC1](README.md)

# Do other machines build the same files?

RC1 was built on Debian 13. On 29 December 2026 we compared it with builds on Ubuntu 24.04.

| Server | Where | Result |
|---|---|---|
| C# | A cloud container and a GitHub runner, two fresh trees on each | **All 15 files match**, in all four |
| Rattle | Two GitHub runners, two fresh trees on each | **All three programs match**, in all four, and equal their verdicts |
| Blood | The same two machines, two fresh trees on each | **None of the three matches RC1**, for the reasons below. The two machines agree on all three once a comment is removed |

The Rattle builds started from clean checkouts with the published compiler and no Bazel cache. RC1's own
builds had [replayed cached actions](rattle-build.md). These did not, and gave the same bytes. The published
compiler has the hash that [a clean machine](../../CLEAN-REBUILD.md#builds) got from its source in one
uninterrupted run of 5 h 28 min.

Every machine ran the server suite on its own copies. All 3,908 schedules passed on every tree, with the
same report as RC1's. [blood-ubuntu.json](blood-ubuntu.json) has the digests of Blood on Ubuntu, equal in
the container and in [run 52481596458](https://github.com/davidfowl/wirelab/actions/runs/52481596458).
That run marks Blood as failed, because it compares with the record from Debian.

The commands for C# and Blood are [the paired build](../README.md#run-it) with `pin` set to RC1. On GitHub
[a workflow](../../../docs/guide.md#a-release-candidate-in-ci) runs them, first in
[run 52480475658](https://github.com/davidfowl/wirelab/actions/runs/52480475658).

## Why does Blood differ?

The hash of the Blood compiler does not fix what it produces. These also decide.

| Part | Without a setting | What we saw |
|---|---|---|
| Code generator | Blood loads whichever LLVM library it finds in the usual places | LLVM 18, 19 and 20 gave three different programs from one source |
| Startup files | Clang takes those of the newest GCC. Their version is also written into the program | GCC 13 and 14 gave different programs |
| Clang and linker release | The system's packages | Debian 13 has 19.1.7, Ubuntu 24.04 has 19.1.1 |
| A comment | Names the GCC package down to its patch | One byte of difference between two Ubuntu machines, in each program |
| Earlier builds in the same tree | Blood keeps its state in `.blood` and builds on it | The same source gave a program 6 KB smaller than a clean tree did |

This container had LLVM 20 only because a graphics driver needs it.

[env.sh](../../../env.sh) now settles the first two. It sets `BLOOD_CC` to
[a small wrapper](../../../scripts/native/clang-19) around Clang 19, which names GCC 13's files where
they exist, and `BLOOD_LD` to LLD. All three programs then came out the same with GCC 14 present and
absent, and with an empty Blood cache. The wrapper must be called `clang-19`. Blood goes by the name, and
under another one it linked without some optimizations, into a program 16% larger.

The [release build](../build.py) starts from a fresh tree and removes the comment, which is never loaded.

The Clang release is left. RC1's own Blood files need Debian's packages. The next candidate should be built on
Ubuntu 24.04, as CI is, so that anyone can repeat it there.

## Can an earlier build leave old code behind?

Not in the case we looked at. We compared what the compiler emitted for the soak server in a tree built
many times and in a clean one. Without the hashes in their names, every function of the server had the same body.
What differed was how they were spread over files, and so which copies Clang could inline.

## Does it change the speed?

No difference we could measure. We ran the same store from each generator 12 times in turn, with 100 open
connections on a shared Xeon.

| Median CPU per request, µs | LLVM 18 | LLVM 19 | LLVM 20 | Clang 19, as pinned |
|---|---:|---:|---:|---:|
| A browser's headers | 15.29 | 15.02 | 14.87 | 15.32 |
| Only `Host` | 11.79 | 12.26 | 12.04 | 11.71 |

Runs of one program differed by more than that. Earlier Blood measurements used the generator their
machine had.
