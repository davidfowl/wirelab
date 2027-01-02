# Did RC12 still hold the upload blocks at rest?

**The shelves were empty after all 20 quiet intervals.** The server
returned 560 MiB in total, the same amount it borrowed. Right after each
wave it had 16.12–16.88 MiB on the shelves. By the next quiet check,
the [timer](../../../../../../src/csharp/BodyBlocks.cs) had dropped the
references. The GC index never advanced between those two readings.

| Local diagnostic, MiB | RSS | Managed estimate | Last GC commit | Pool |
|---|---:|---:|---:|---:|
| Quiet after wave 1 | 86.41 | 40.65 | 45.24 | 0 |
| Quiet after wave 11, highest RSS | 141.56 | 49.07 | 83.59 | 0 |
| Quiet after wave 20 | 113.75 | 32.77 | 57.21 | 0 |
| One aggressive collection | 57.48 | 0.42 | 0.75 | 0 |
| Two seconds later | 56.29 | 0.43 | 0.75 | 0 |

**Much of the memory was reclaimable.** The large object heap held
76.64 MiB at the GC reported for wave 11. Of that, 47.51 MiB was
fragmentation. Both the large private arrays delivered to handlers and
the 128 KiB staging blocks can land on this heap. We cannot assign those
gaps to specific arrays. By the last ordinary reading the large object
heap measured 43.63 MiB with 12.00 MiB of fragmentation. After the
diagnostic collection it measured 0.13 MiB.

This helps explain how RSS can grow even when the upload pool lets go.
It is one instrumented local process. It cannot establish the heap
composition of the [failed Azure trial](../#what-failed-in-the-upload-waves)
or rule out slow growth. The [separate 80-wave comparison](https://github.com/davidfowl/wirelab/issues/4#issuecomment-8309757492)
found higher typical late RSS for RC12 than RC11. Keep the failure and
the existing limits. Forcing collections on the production path would
need its own CPU and latency justification.

## What did we measure?

The [Azure wave record](../recovery/waves.json.gz) has no GC counters.
Here we used the same [wave driver](../../../../97696b55/resources/check.py)
and a local server with a [diagnostic startup hook](Observer.cs).
Each wave filled 32 MiB of upload credit with eight uploads, observed a
503, replaced a reset upload, verified the eight checksums, and checked
credit and connectivity. Uploads went straight to the origin. Two marker
requests per wave went through nginx.

[The driver](observe.py) sampled at recovery and again on each 30-second
boundary. The hook counted bytes in the five block sizes under each shelf's
lock. Counts are sequential, with no traffic during sampling. A balance of
bytes lent and returned cannot identify individual arrays. After the
twentieth quiet reading the hook requested one aggressive compacting Gen 2
collection. The final reading followed two seconds later.

[Measurements](data.csv) use bytes for the .NET memory columns and KiB for
Linux `smaps_rollup`. `total` is `GC.GetTotalMemory(false)`, which may
include unreachable objects. `committed`, `heap`, `frag`, `loh` and
`loh_frag` describe the last GC at `gc_index`. A block that loses its
last reference after this GC can still occupy memory. Do not sum these
columns. RSS also includes native and shared pages.

The hook adds a thread, uses reflection, takes locks and allocates. The
local process used four logical processors as seen by .NET, a 96 MiB
managed heap limit, 64 connection slots and a 512 descriptor limit.
There was no dedicated 512 MiB cgroup. The final collection changes the
process. None of these observations replace the Azure samples or change
the release check.

## Reproduce locally

Run `python3 -B evidence/server_build/d51511ae/resources/azure/gc/report.py`
on the saved CSV. For a new diagnostic use Linux x64, SDK 11.0.101,
runtime 11.0.1, the six files in [the RC12 load manifest](../../../load/dotnet.json)
and the nginx binary recorded below. The measured local build matched
those six hashes. The controller was `0cc6dc3365875db52e636f2a6ec1256f8db4732f`.
The drivers here are formatted for reading. Use a fresh directory so the
diagnostic cannot overwrite a past measurement.

```bash
# From the repository root. APP contains the six RC12 files.
set -e
source env.sh
src=evidence/server_build/d51511ae/resources/azure/gc
d=$(mktemp -d)
cp "$src"/{observe.py,Observer.cs} "$d/"
cp "$NGINX" "$d/nginx"
echo "a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140  $d/nginx" | sha256sum -c -
python3 -B - "$APP" "$d" <<'PY'
import hashlib, json, pathlib, shutil, sys
app, dest = map(pathlib.Path, sys.argv[1:])
record = json.loads(pathlib.Path("evidence/server_build/d51511ae/load/dotnet.json").read_bytes())
for name, digest in record["files"].items():
    file = app / pathlib.Path(name).name
    if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
        raise ValueError(file.name)
    shutil.copy(file, dest)
PY
p=$(dirname "$(readlink -f "$(command -v dotnet)")")
refs=()
for file in "$p"/packs/Microsoft.NETCore.App.Ref/11.0.1/ref/net11.0/*.dll
do
    refs+=("-r:$file")
done
dotnet "$p/sdk/11.0.101/Roslyn/bincore/csc.dll" -nologo -target:library -optimize+ \
    -out:"$d/Observer.dll" "${refs[@]}" "$d/Observer.cs"
PYTHONPATH=. python3 -B "$d/observe.py"
python3 -B "$src/report.py" "$d/data.csv"
```
