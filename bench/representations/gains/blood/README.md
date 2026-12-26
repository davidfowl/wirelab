# A single selected Blood field

[Issue #315](https://github.com/davidfowl/wirelab/issues/315) follows the
[earlier slot experiment](../../storage/). That experiment added another
optional pointer to each copied header selection. A path-only projection
and a matched endpoint's single field are mutually exclusive. A tagged
choice can carry either borrow in the same space. A native test caps
`HeaderSelection` and `SelectedValues` at 64 bytes each.

The [buffered policy](../../../../src/blood/request.blood) owns one value
buffer and a count for this request head. This takes space even on a miss,
but allocates no heap storage for an absent field. The first matching line
stores its value. For Host the callback borrows the effective authority
instead. Subsequent matching lines mark an excess without growing storage.
They still go through the same protocol checks. A required field needs
one line, an optional field permits zero or one. Admission checks these
rules before taking a permit or sending Continue. Repeated selections
keep the ordered vector and trailers use independent storage.

## Replay

Use a clean [b0d40b83](https://github.com/davidfowl/wirelab/tree/b0d40b83)
checkout beside the candidate and run from the candidate root with Blood
0.0.19. Choose an available CPU.

```sh
source env.sh
out=$(mktemp -d)
taskset -c 1 python -B bench/representations/storage/blood/probe.py ../wirelab-base . "$out"
(cd src/blood && BLOOD_NO_VERDICT_CACHE=1 blood test --engine native && blood lint)
```

The [probe](../../storage/blood/probe.py) exercises request construction,
a GET start line, Host and selected fields, authority, admission, handler
access and release. It checks the number and content of selected values.
The results exclude line assembly, transport and response writing.
[Before](before.json) and [after](after.json) record allocation counts
and requested heap bytes per iteration. The two runs shared a CPU with
other work. Use the paired socket study for CPU comparisons.

| Workload | Allocations per iteration | Heap bytes per iteration |
|---|---:|---:|
| No selection | 3 → 3 | 216 → 216 |
| Optional, absent | 3 → 3 | 216 → 216 |
| Optional, 16 bytes | 5 → 4 | 512 → 248 |
| 32 ordered lines | 39 → 39 | 5,112 → 5,112 |
| Required, empty | 4 → 3 | 480 → 216 |
| Required, 16 bytes | 5 → 4 | 512 → 248 |
| Required, 4 KiB | 5 → 4 | 4,584 → 4,320 |
