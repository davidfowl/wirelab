[Server RC1](README.md)

# Do other machines build the same files?

RC1 was built on Debian 13. On 29 December 2026 we compared it with builds on Ubuntu 24.04.

| Server | Where | Result |
|---|---|---|
| C# | A cloud container, two fresh trees | **All 15 files match**, in both trees |
| Rattle | A GitHub runner, [run 52465824355](https://github.com/davidfowl/wirelab/actions/runs/52465824355) | **`store` matches** and equals its verdict. `hello` and `handler_checks` were not built there. The run was at `6cfa5836`, whose Rattle server sources are RC1's |
| Blood | The same container, two fresh trees | The two trees agree. **None of the three matches RC1** |

The Rattle build started from a clean checkout with the published compiler and no Bazel cache. RC1's own
builds had [replayed cached actions](rattle-build.md), so this checks one of its three programs from source.

The commands for C# and Blood are [the paired build](../README.md#run-it) with `pin` set to RC1.

## Why does Blood differ?

The hash of the Blood compiler does not fix what it produces. Three parts of the machine do.

| Part | Without a setting | What we saw |
|---|---|---|
| Code generator | Blood loads whichever LLVM library it finds in the usual places | LLVM 18, 19 and 20 gave three different programs from one source |
| Startup files | Clang takes those of the newest GCC. Their version is also written into the program | GCC 13 and 14 gave different programs |
| Clang and linker release | The system's packages | Debian 13 has 19.1.7, Ubuntu 24.04 has 19.1.1 |

This container had LLVM 20 only because a graphics driver needs it.

[env.sh](../../../env.sh) now settles the first two. It sets `BLOOD_CC` to
[a small wrapper](../../../scripts/native/clang-19) around Clang 19, which names GCC 13's files where
they exist, and `BLOOD_LD` to LLD. All three programs then came out the same with GCC 14 present and
absent, and with an empty Blood cache. The wrapper must be called `clang-19`. Blood goes by the name, and
under another one it linked without some optimizations, into a program 16% larger.

The third is left. RC1's own Blood files need Debian's packages. The next candidate should be built on
Ubuntu 24.04, as CI is, so that anyone can repeat it there.

## Does it change the speed?

No difference we could measure. We ran the same store from each generator 12 times in turn, with 100 open
connections on a shared Xeon.

| Median CPU per request, µs | LLVM 18 | LLVM 19 | LLVM 20 | Clang 19, as pinned |
|---|---:|---:|---:|---:|
| A browser's headers | 15.29 | 15.02 | 14.87 | 15.32 |
| Only `Host` | 11.79 | 12.26 | 12.04 | 11.71 |

Runs of one program differed by more than that. Earlier Blood measurements used the generator their
machine had.
