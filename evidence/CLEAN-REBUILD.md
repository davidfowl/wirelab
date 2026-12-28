# Clean rebuild from pinned sources

A rebuild for [#11](https://github.com/davidfowl/wirelab/issues/11) on a machine that had never built this project, on 27 and 28 December 2026 (UTC). This is a rebuild by an agent. It is **not** the independent review, which stays open.

**Outcome: everything needed for the three servers built from pinned sources. The full verification did not pass.**

- The Rattle and Blood compilers match the recorded hashes. The Rattle bootstrap was one uninterrupted run.
- The C# servers at the recorded revision match the recorded result byte for byte.
- Three Blood digests differ from the record, probably because of a different linker.
- `./verify.sh` exited with 134. The machine has no IPv6, and a C test needs it.
- We ran the rest separately. Nine more commands failed. Seven fail again when run alone. Two passed.
- Two build checks outside `verify.sh` also fail at this commit.

A [later comparison of the three server builds](server_build/) checks
the programs used by the public server suite at a different revision.
The failures and review requirements below remain part of this record.

## Commit and machine

Candidate: `44d991a80f10731147c328c7c340f3490e40db86`. All results are for this commit unless another is named. No tracked file was changed.

| | |
|---|---|
| System | Ubuntu 24.04.5, Linux 6.18.44, KVM virtual machine, IPv6 disabled at boot |
| CPU, memory | 4 CPUs, Intel Xeon 2.30 GHz, 15 GiB, no swap |
| Disk | 252 GB, 60 GB available at the start |
| Not there before | `../.tools`, `../scratch`, `~/.blood`, `~/.cache/bazel`, `~/.nuget` |
| Already there | `~/.cargo` and `~/.rustup` with stable Rust 1.100.1, Java 21, Python 3.13.18, GCC 13.3, Clang 18, Go |
| Added with apt | Clang and LLD 19.1.1 (Ubuntu), zstd 1.5.5 |

The network blocked `builds.dotnet.microsoft.com`, `bcr.bazel.build` and `deb.debian.org` at first. David allowed them before the builds.

## Builds

| Command | Time | Exit |
|---|---:|---:|
| `scripts/setup-toolchains.sh` | 17 s | 0 |
| `python3 src/c/setup-proofs.py ../.tools/c-proofs` | not timed | 0 |
| `scripts/setup-rattle.sh --source` | 5 h 27 m 58 s | 0 |
| `blood pkg fetch && blood check` in `comparison/blood-http` | 8 s | 0 |
| `python evidence/check-blood-repeat.py --install` | 15 s | 0 |
| `python evidence/blood_build/check.py --contrast` | 11 s | **1** |
| the same at `969d01a`, the recorded revision | not timed | 0 |
| `python evidence/check-dotnet-repeat.py` | 7 s | 0 |
| `python evidence/dotnet_build/check.py` | 3 s | **1** |
| `python evidence/dotnet_build/check.py --servers --revision 5ff40eb27eb866ed3b8ff040e0cd53c9644cb2f8` | 111 s | 0 |
| Bazel build of seven native Rattle programs | 941 s | 0 |

The bootstrap ran from 17:11:58 to 22:39:57 in one boot with no gap in its heartbeat. Only light work ran beside it: a tool download, reading files and fetching Git history.

**`blood_build/check.py`** stops with `first hello: unexpected store, private=True selected=False`. It passes at `969d01a` on this machine, so a later change is the likely cause. We did not find which one.

**`dotnet_build/check.py`** cannot restore `Microsoft.NET.ILLink.Tasks` (NU1101). The check allows only the source tree as a package source. `29cdb028` (#295) set `IsAotCompatible` in `Http11.csproj`, which probably added the need for this package.

## Hashes compared with the record

| Output | SHA-256 here | Record |
|---|---|---|
| Rattle compiler, stages 4 and 5 and installed | `f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0` | same |
| Blood 0.0.19 compiler | `64eca06fd298496edcc7b99600f6f7dbee20939b64cfa46b2c255155e76c573d` | same |
| C# servers at `5ff40eb2` | the whole [result.json](dotnet_build/result.json) | same |
| Rattle `hello` | `e8f0e5616972d0554670d261f66721f5634e3ba45acd154fa5ad483d585da9dc` | same as the canary results |
| Rattle `handler_checks` | `3d71797b6639e4e4451cb94524187a0101923dd0cf4a09a1aa27794dbea76c44` | same as the worker recovery soak |
| Blood `hello` at `969d01a` | `368122f418d8cd5063614acba66ba8e15d7b0c1fdbfae7dddb0fa3d12aab0b73`, 498,352 bytes | **differs**: `41e6f06c34266f90af8061f222b2494f2ce4e507ccb7bc643955e9ac5c4d2878`, 499,472 bytes |
| Blood hints at `969d01a` | `a56d91380ed2caee4f6cc0b5e78da58430cdaa53fe4a1f89b680c79c01fbcf12`, 502,296 bytes | **differs**: `8533592f05e7437afecf169f1a5e1247067a57400317ffad6eb41dec9f48d342`, 505,720 bytes |
| Blood empty-store control at `969d01a` | `5076306172fdf048fb86501f9c95a7b1a4eb6b8659199c3f0c98dec7a307b5fe`, 503,528 bytes | **differs**: `a31988a7608c88ff968cf2409ad1f6b788cd5ec9cc9354e272194e97e3cf8975`, 506,616 bytes |

Likely reason for the three Blood differences: this machine linked with Ubuntu LLD 19.1.1 and GCC 13.3 start files, and the programs contain those version strings. The record used Debian's 19.1.7. We did not test this by linking with 19.1.7. The repeat builds here agreed with each other.

These have no comparable record, because the recorded sources were older:

| Output at the candidate | SHA-256 |
|---|---|
| Blood `wire`, the same from two folders | `14ef6a9dbbc420a70567450f92a243cbc0fa78a2f80d1b31495b15ff30efb519` |
| Blood `hello`, the same twice | `228af484671bc8a3c69a35b9baa7ee76d9baa3b20aaff5aadc90d680967701d2` |
| C# `Direct.dll`, the same from two folders | `5bca20108bf4dd6f59c89f16c6d0c68e35744936808964c4edbfa4dc78777861` |
| Rattle `wire` | `0cc16061af08d702323c2fbcc07d90631f576d1528d4907c2380e78887733320` |
| Rattle `store` | `f71916abb668ca1afadba95e65fd7590aa168ca6b51ce324a781034fbf3fabd8` |
| Rattle `client_example` | `c2262e33caa5f75cfb7ccfab761dee77444ef183c7b25ba370c49fbec38c48db` |
| Rattle `activation` | `692d2ebafeb083b15e8a58a0e709e5bcef2c25e80c1b429a270e0a01802c125d` |
| Rattle `duplex_progress` | `a13b936b16dd7fb751fae2ca3009e0ebd6fa9e3ae3d091528a816b9ce432317e` |

All seven Rattle programs are byte for byte the same as their verdict files.

## Verification

`./verify.sh native` ran from 23:00:40 to 23:10:05 and **exited with 134**. It stopped in `src/c/check.sh`:

```
test_address.c:53: main: Assertion `listener' failed.
```

This test listens on IPv6 loopback, which this machine does not have. Everything before it passed, including the C proofs.

We then ran the remaining commands with a copy of the script that records a failure and goes on. No command was removed or changed. In the C checks, only the address test was allowed to fail. It failed in all four modes and everything else in C passed. The rest took from 23:10 to 02:04 and reached the end, with these failures:

| Command | What happened | Run alone |
|---|---|---|
| `bench.blood.duplex.run` | The test expects five workers to fit in ten threads. The listener now counts one more for its watch, so it refuses. | fails |
| `dotnet build bench/csharp` | The project also compiles `continuations/Program.cs`, so it has two entry points (CS8802) | fails |
| `bench.upload_storage … --aborts` | Needs the program above | fails |
| `tests.library.head_timeline` | The test expects Rattle to set the socket timeout again after a reply. `182cc1e8` (#297) stopped setting an unchanged timeout. | fails 3 of 3 |
| `evidence/check-fuzz.py` | Two altered Blood copies are not caught, see below | fails |
| `evidence/check-cve-public.py` | Three altered Blood copies are not caught and one does not compile, see below | fails |
| `evidence/check-targets.py` | One altered Blood copy does not compile: "read on before judging the target" | fails, the other Blood copies and Rattle pass |
| `tests.library.native`, waiting-client mode | The test itself stopped: two of its buffers had the same hash code | passes 3 of 3, and the whole command passes |
| `evidence/check-slow-requests.py` | A Rattle check got 15 of 100 replies, once | passes 2 of 2 for Rattle, and for Blood |

A script that stops at a failure skips what follows, so we ran each remaining rule and language by itself. These Blood controls do not work at this commit:

- Not caught by either script: "skip any two bytes after chunk data" and "finish a body at the last chunk size".
- Not caught by `check-cve-public.py`: "answer an unused body that was cut short".
- Does not compile: "skip a chunk extension without reading it".

The unchanged Blood server passes the same tests. The controls edit `server.blood`, and Blood now also reads request bodies in other files, which probably explains why the edits have no effect. All other Blood rules, and all rules for C# and Rattle, are caught.

## Not done

- A complete pass of `./verify.sh`. It needs a machine with IPv6 and fixes for the seven failures.
- The C address test, and the upload abort check in `bench/csharp`.
- The Blood build check at the candidate commit.
- Linking Blood with Debian's LLD 19.1.7, to confirm why those hashes differ.
- The cause of the single slow-request failure.
- The independent review.
