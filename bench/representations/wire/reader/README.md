# Where does a buffered line spend CPU?

[#314](https://github.com/davidfowl/wirelab/issues/314) · [Wire.cs at 95e1c67](https://github.com/davidfowl/wirelab/blob/95e1c67/src/csharp/Wire.cs) · [Raw observations](samples.csv)

For short, complete fields, test calling the existing `TryBufferedLine`
directly from a field loop. On a miss the caller must preserve the first
stop for `ReadMore` and keep all line limits, cancellation, deadline and
error checks. Test an actual request loop before changing the library.
There is little evidence here for changing the wide-line scanner.

Median process CPU in ns per checked line over eight rotations.

| Path | 12 bytes | 4,096 bytes |
| --- | ---: | ---: |
| Search for the first stop | 13.47 | 448.93 |
| BufferedLength including CRLF checks | 20.77 | 428.68 |
| TryBufferedLine | 26.51 | 438.18 |
| ReadLineBytes, already buffered | 38.01 | 464.41 |
| Identical ReadLineBytes control | 40.58 | 468.54 |
| One complete refill | 230.59 | 1,103.42 |
| Two reads split halfway | 394.33 | 1,276.29 |
| Two reads split between CR and LF | 362.85 | 1,336.12 |

For 12 bytes the direct buffered check took **26.8% less CPU** against the
mean of the two ReadLineBytes controls within each rotation, beating both
in 7/8. The median absolute gap between those controls was 9.0% of
their mean. At 4 KiB the change was −5.1%, below both in 4/8 with an
8.1% control gap. The short-case result includes completion checks and
different inlining. It cannot isolate the cost of ValueTask itself.

[Reader.cs](Reader.cs) adds a partial class in a disposable library copy.
Search checks the stop index. BufferedLength also checks the returned
length. Both buffered readers check the exact borrowed slice and cursor.
Refill cases include synchronous stream copies and compare all returned
bytes and the untouched next field. Those extra checks and different
call sites make it misleading to subtract adjacent rows as stage costs.

Every timed batch allocated zero bytes on the calling thread after
warmup. Each reader held 8,192 bytes of input capacity, plus another
8,192 after either split. This excludes initial rentals and final clearing.
No socket or suspended operation is involved.

In a separate FullOpts capture, the timed loop inlined TryBufferedLine.
ReadLineBytes remained a call to a 257-byte method that calls
BufferedLength (156 bytes). ReadMore.MoveNext (1,779 bytes) included a
bulk Memmove call and Fill.MoveNext took 1,727 bytes. These are static
sizes in this caller context. Production callers may inline differently.

## Replay

Linux x64, Xeon Platinum 8573C, SDK 11.0.101, runtime 11.0.1, one logical
.NET processor and tiering off. Each rotation starts a fresh process,
moves the first case by one and warms each case for one eighth of its
timed count. The driver samples the child process CPU clock around the
batch handshake. Wall time and allocation counters bracket just the loop.
Other workloads shared the host.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=1 DOTNET_TieredCompilation=0
root=$(mktemp -d)
out="$root/reader"
probe=bench.representations.wire.reader.run
taskset -c 3 python -B -m "$probe" build "$out"
flock "$root/timing.lock" taskset -c 4 python -B -m "$probe" run "$out" > "$out/samples.csv"
python -B -m "$probe" report "$out/samples.csv"

printf '%s\n' {1..32} | DOTNET_JitDisasm='Wire:* *Batch* *MoveNext*' \
  DOTNET_JitDisasmAssemblies=Http11 DOTNET_JitStdOutFile="$out/jit.asm" \
  flock "$root/timing.lock" taskset -c 4 dotnet "$out/out/Http11.dll" 0 > "$out/jit.log"
awk '/^; Assembly listing for method/{n=$6}/^; Total bytes of code/{print $6,n}' "$out/jit.asm"
```

Use available CPUs and the same lock as other concurrent measurements.
