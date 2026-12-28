# Does a short first rental change what arrives?

Both .NET 11 builds passed every field width from **2 through 8,192**
in three layouts. Width includes `X:`, so two bytes is an empty value,
three is a one-byte value, and 8,192 is the largest field line. Each
connection carries two GETs with different targets and field contents.
The probe checks the first request again after reuse and disposal, both
complete replies (including Date and final close), and all outcome counters.
That covers 49,146 GETs per build before timing.

[Lines.cs.in](Lines.cs.in) supplies the head through Host in one read,
then offers the test field plus both CRLFs three ways.

* **0** offers as much as fits. The entire line including CRLF fits
  through width 8,190. At 8,192 the terminator needs a second read.
* **1** offers one byte and then as much as fits. This exercises a
  short prefix followed by a longer copy.
* **256** offers up to 256 content bytes. When 256 fit, the next read
  contains exactly one byte, forcing growth on that byte at width 257.

Reads complete synchronously. This isolates segmentation from suspension.
The measured widths run in increasing order on stock then scratch and
decreasing order on scratch then stock, one .NET 11 Release process per
launch with JIT tiering off. Each cell warms 256 connections then measures
4,096. Process CPU and driver-thread managed allocation include the peer
and reply checks. Pool reuse can hide differences in leased capacity.
These costs cannot establish an improvement in peak memory or socket CPU.

From the repository root, replay the [96 rows](trials.csv) or run a
fresh comparison with the [same harness](run.py). The [DLL hashes](builds.sha256)
identify this run. Different build paths can change them.

```bash
m=bench.deployment.footprint.first_fill.writer.reconnect.frames.scratch.lines
python -B -m "$m.report"
export DOTNET_PROCESSOR_COUNT=4
w=$(mktemp -d)
python -B -m "$m.run" build "$w"
python -B -m "$m.run" check "$w"
taskset -c 0-3 python -B -m "$m.run" capture "$w" > "$w/trials.csv"
python -B -m "$m.report" "$w/trials.csv"
```

## Results

All 786,432 measured GETs passed. Driver-thread allocations tied across
all 48 pairs, including 1,120 B/GET at width 255 and 1,128 B/GET at
both 256 and 257. With warm pools, the byte counter measures new
allocations. It cannot tell us the size of a lease. Summed process CPU over the same
24 cells was 11.32% lower for scratch in forward order and 5.53% higher
in reverse order. These short runs do not settle the CPU comparison.
