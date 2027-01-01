# Which upload buffers survive a request?

In [our first upload run](../../UPLOADS.md) the C# listener reserved 48 MiB of request content in each wave. After the last wave its process occupied 261 MiB. We needed to separate the lifetime of the handler's array from the lifetime of the storage used to fill it.

## First, count the arrays

The [diagnostic listener](../PoolProbe.cs) holds a weak reference to each array delivered to the echo handler. It also observed the shared byte pool through .NET events. Since the server [keeps its own blocks](#does-the-next-burst-find-its-blocks), it reads the server's count of bytes lent and returned instead. The [driver](../../upload_storage.py) checks each echo, a pipelined GET, EOF and socket recovery before requesting a sample. After the last wave it asks for a full collection with `GC.GetTotalMemory(true)`. No production path triggers a collection.

| One instrumented process per variant, eight waves | [Original](before.csv) | [64 KiB blocks](64k.csv) | [128 KiB blocks](after.csv) |
| --- | ---: | ---: | ---: |
| Largest rental | 8 MiB | 64 KiB | 128 KiB |
| Pool allocation events, MiB | 71.7 | 70.3 | 16.4 |
| Pool drops and trims, MiB | 0 | 62.2 | 0 |
| Handler arrays alive immediately before collection | 12 of 32 | 8 of 32 | 4 of 32 |
| Handler arrays alive after collection | 0 | 0 | 0 |
| Managed heap after collection, MiB | 72.2 | 8.7 | 17.0 |

The original upload path repeatedly copied the entire prefix into a larger rental. After the final chunk, it copied again into an application-owned array. The weak references show that the handler arrays were collectible in these runs. Pool allocations less observed drops and trims account for most of the remaining managed heap. This is an estimate from event volumes. It cannot establish individual object ownership or explain all resident pages.

The observer filters on the shared byte pool ID and buffers of at least 64 KiB. Numbers in the CSV for rentals, returns, allocations and discards are cumulative bytes. A rental can reuse a previously returned array. A drop can occur after a return. The observer allocates and changes scheduling, so we measured CPU separately.

## Which change helped?

[BodyBuffer](../../../src/csharp/BodyBuffer.cs) keeps full blocks and one partial tail. Every fully staged byte is copied at most once into the final array. Large fixed uploads move to their private array at a growth point once at least half their content has arrived. A chunked upload waits for the end of the message. All staging blocks are cleared and returned before the public handler can retain the body. The request API is unchanged.

The 64 KiB cap left less live memory after collection, but incurred repeated drops and new allocations. We chose 128 KiB for the lower cumulative allocation in this workload. This is a tuning choice. The pool may return a larger array than requested. A contiguous private array and the staging blocks can coexist during the copy.

## Then compare the actual examples

[Four process pairs](pairs.csv) used the [same four uploads](../../UPLOADS.md) per wave, with eight waves per process. We alternated which version started first on shared Linux with four CPUs of quota, a 16 GiB memory limit and SDK 11.0.101. The current and baseline commands ran sequentially. Both examples used default tiering and had no event listener or forced collection.

| Measure | Baseline | Bounded rentals |
| --- | ---: | ---: |
| Median final RSS across four processes | 275.6 MiB | 148.6 MiB |
| Range of final RSS | 244.3–290.8 MiB | 102.0–194.1 MiB |
| Median final VmHWM across four processes | 277.5 MiB | 148.6 MiB |
| Median server CPU across 32 waves | 347.9 ms | 294.5 ms |

Final RSS and per-process median CPU fell in all four pairs. Individual CPU samples varied widely. The last wave of the first pair cost 430 ms before and 1,365 ms after. General speed, tail latency, steady-state memory and [short GET performance](https://github.com/davidfowl/wirelab/issues/5) require separate measurements. This experiment gives no process memory ceiling.

## Does the next burst find its blocks?

**With our own stock it does, and the server allocates 44% less beyond the burst uploads.** RC11 [missed its allocation limit](../../../evidence/server_build/d994cb7c/resources/#where-do-the-bytes-come-from) at 100 requests a second by 5%. Most of the excess was blocks that receive uploads. The shared pool had let go of them between bursts.

[BodyBlocks](../../../src/csharp/BodyBlocks.cs) now keeps them. We ran the [release traffic](../../soak/origin/) behind nginx at 100 requests a second, three minutes per run, with four CPUs and a 96 MiB managed heap on one shared machine.

| Build | Allocated beyond the 4 MiB uploads, MB | Peak RSS, MiB |
| --- | --- | --- |
| Shared pool | 1,402 · 1,351 · 1,348 · 1,356 · 1,353 · 1,337 · 1,380 · 1,371 | 153 to 157 |
| Shared pool, no clients that reset | 513 | 156 |
| Shared pool, no bursts | 1,265 | 79 |
| At most 32 blocks of each size | 1,847 · 1,813 | 154 · 155 |
| At most 128 of each size, one lock | 745 · 748 · 785 · 758 | 153 to 157 |
| The same, one shelf per CPU | 753 · 761 | 155 · 156 |
| **The same, and new blocks start cleared** | **776 · 755** | **154 · 155** |

The figure is all managed allocation less 4 MiB for each checked burst upload. It is not the release measure, which a [release run](../../soak/origin/#release-limits) has to take. Too small a stock is worse than the shared pool, because a burst takes more blocks than it holds.

One lock for everything passed every test and this traffic. It failed only when we timed the buffer alone, filling and dropping it in a loop:

| Body, threads | Shared pool | One lock | One shelf per CPU |
| --- | ---: | ---: | ---: |
| 8 KiB, one | 0.14 to 0.18 µs | 0.14 to 0.18 | 0.16 to 0.18 |
| 8 KiB, four | 0.2 | 3.8 to 4.3 | 0.3 to 0.4 |
| 64 KiB, four | 2.7 to 3.5 | 21 to 24 | 4.1 to 4.5 |
| 512 KiB, four | 23 to 26 | 73 | 23 to 30 |

So with four busy threads a small upload pays about 0.15 µs for its place in the stock, and one of 64 KiB about 1 µs. An exchange over a socket costs more than ten.

## What catches a mistake?

* [Lean](../../../lean/BodyStorage.lean) proves that copying full blocks followed by the valid part of the tail preserves the content regardless of segmentation or unused bytes. The representation invariant is an assumption about the caller.
* [The CIL check](../../../evidence/check-body-storage.py) extracts the complete fixed-length allocation decision from the Release assembly. [Lean](../../../lean/BodyStorageIL.lean) relates its signed comparisons to the rule for nonnegative received and declared lengths through 16 MiB. The decoder recognizes one instruction sequence and a control. Changing the multiplier from two to three would admit a 24 KiB private allocation with only 8 KiB staged. The proof excludes this. [The caller check](../../../tests/server/admission/grow_call) also checks the compiled arguments, branch and private capacity. Passing the incoming byte as already staged escapes the helper proof and fails the caller check. The allocator, copy instructions and runtime remain outside both proofs.
* [Native wire cases](../../../conformance#storage-and-reuse) check content and suffix bytes. [BodyLifetime](../../../tests/library/csharp/BodyLifetime.cs) retains the first request across the next request and connection disposal. [Abort checks](../../upload_storage.py) hold a partial fixed or chunked upload until at least 256 KiB of rentals are outstanding, then trigger EOF or cancel the listener. All four paths returned 327,680 observed bytes and delivered no body in this run. Omitting `ReleaseBlocks()` from `Dispose` in a temporary build left 327,680 rented and zero returned on the first check. The assertions check balance, not a one-to-one mapping of array identities.

## Reproduce

From the checkout that added this report, use the current diagnostic program with both versions of the library. Run the following in Bash on Linux.

```sh
source env.sh
tmp=$(mktemp -d)
git archive 6a39c23 global.json src/csharp examples/csharp | tar -x -C "$tmp"
mkdir -p "$tmp/bench/csharp"
cp bench/csharp/*.cs bench/csharp/*.csproj "$tmp/bench/csharp/"
dotnet build "$tmp/examples/csharp" -c Release
dotnet build "$tmp/bench/csharp" -c Release
dotnet build examples/csharp -c Release
dotnet build bench/csharp -c Release
out=bin/Release/net11.0
python -m bench.uploads --compare-csharp "$tmp/examples/csharp/$out/Example.dll" --pairs 4 --trials 8
python -m bench.upload_storage "$tmp/bench/csharp/$out/AllocationProbe.dll"
python -m bench.upload_storage "bench/csharp/$out/AllocationProbe.dll"
python -m bench.upload_storage "bench/csharp/$out/AllocationProbe.dll" --aborts
dotnet build verification/inspect -c Release
dotnet build tests/library/csharp -c Release
dotnet "tests/library/csharp/$out/Checks.dll" body-lifetime
python evidence/check-body-storage.py
```

For the smaller-block experiment change only the block cap in a temporary copy of the new library and rebuild the probe. For the cleanup control copy the new BodyBuffer into the temporary source tree, remove its call to ReleaseBlocks in Dispose, rebuild the temporary probe and run it with `--aborts`. The first balance assertion should fail.

The measured Http11.dll SHA-256 values identify the actual builds. The original example came from the preceding experiment. The diagnostic baseline was rebuilt from the same library sources.

```text
bdd9889872f6f64ba20c0e28cd5eb4f0b031ee6a6c8926f12cae69fa3f0963df  baseline example
bbbd9720650b2341bad4f12127f6e7a12898046e0cff3b3e97c4ba4a8b151fc7  baseline probe
f68d5e94d4591c54e795604b06517833695b3500c5dd508e61b34c10385ac0c1  current example and probe
```
