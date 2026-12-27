# Did we check the code we timed?

**The two ordinary Native AOT executables reproduced byte for byte.**
For both stock and inline, the DLL named by the native compiler matched
the managed library used for the [first-read comparison](../). The
proof covers properties of the extracted IL model. Native code generation
and the runtime remain trusted.

## From the measurement to the proof

1. [Build](build.py) stock and inline in separate clean trees from
   `caf0ee68`. Apply the [single edit](../../edit.py) only to inline.
   Map the source root to the original virtual path so portable PDB
   document names repeat in a different build directory.
2. Read each `Store.ilc.rsp`. Require a single reference to the
   Release `Http11.dll` from that tree. Check the Store input and
   output, Linux x64, optimization, server GC and dynamic code setting.
   Keep the referenced DLL and its portable PDB.
3. At build time [match](../../../../heap/sustained/parked/native/build.py)
   the GNU build IDs of `Store` and `Store.dbg`. Check the runtime async
   entry and resume symbols for `Session`, `RequestLine` and `Fill`.
   The detached native symbols are discarded after this check.
4. [Compare SHA-256](pins.py) for each executable and DLL with the
   [original](../../trials.jsonl), [paced](../../paced/trials.jsonl) and
   [retained](../../paced/retained/trials.jsonl) manifests. These archives
   recorded the companion DLL under `jit/Http11.dll`. The [build IDs
   and portable PDB hashes](symbols.json) come from the rebuild. A local
   byte comparison also matched all six retained files from the paced run.
5. [Replay](check.py) the folded comparison, slot check and Lean
   proofs on the two compiler inputs. Check hashes again before and
   after the wire tests. [Controls](test_native.py) reject mixed files
   and altered compiler references or settings.

This assumes MSBuild and ILC used the recorded arguments and that the
inputs stayed unchanged during compilation. A matching build ID ties a
symbol file to an executable. It says nothing about the behavior of the
instructions. The original direct extraction still fails for inline.
The [extra assumptions of the folded comparison](../#what-remains-trusted)
still apply. This covers the ordinary servers only. The GC probes have
different code.

## What happened on the wire?

Both executables passed **535 cases each** using the timed 52-byte
`GET /stored-body` and payload `00 01 02`. The client half-closed at
every byte boundary with and without an optional leading CRLF, counting
the empty prefix once. Each cut ran on a fresh connection and after one
or two GETs, either pipelined or after reading all earlier replies.

| Final input before EOF | Expected outcome | Cases per executable |
| --- | --- | ---: |
| Empty or just the optional CRLF | Silent close after any prior replies | 10 |
| Incomplete head, including a lone CR | Empty 400 with Connection close, then EOF | 515 |
| Complete GET | 200 with the exact stored bytes, then EOF | 10 |

These counts are client scenarios. TCP can coalesce writes. The test
does not force a particular server read schedule. Both builds also
passed the [existing checks](../../native.py) for delayed input, response
framing, pipelines, replacement and 16 Lean-generated histories.
The run used a locked loopback port because this host denied network
namespace creation. No deployment or new timing run was involved.
The [paired CPU miss](../../paced/) keeps the change experimental.

## Repeat from the repository root

Use Linux x64, .NET SDK 11.0.101 with runtime and ILCompiler 11.0.1,
g++ 14.2.0, GNU binutils 2.44 and Lean 4.19.0. Keep the pinned commit
available to Git. Use an executable filesystem for the output.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=4
dotnet build verification/inspect -c Release --disable-build-servers
m=bench.deployment.footprint.first_fill
out=$(mktemp -d)
export WIRELAB_NATIVE_PAIR="$out/pair"
python -B -m "$m.checked.native.build" "$WIRELAB_NATIVE_PAIR"
python -B -m unittest "$m.checked.native.test_native"
python -B -m "$m.checked.native.check" "$WIRELAB_NATIVE_PAIR"
for run in "$m" "$m.paced" "$m.paced.retained"
do
    python -B -m "$run.report"
done
```

The three reports check the recorded process hashes against the
manifests. If the tools produce different bytes, investigate the
difference before attributing these results to a different build.

Codex reviewer `admission_gap_reviewer` independently rebuilt 3d9af0a3
on the same host and toolchain. All three native control tests passed
and all six files compared byte for byte. That second run covered the
build and controls only.
