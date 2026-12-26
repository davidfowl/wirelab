# Blood initial head scratch

The #304 trial applies only to a disposable copy of the reader at `6e6864e`.
The application owns one private line buffer per connection. On leaving the
initial head reader, a deferred cleanup clears the length or drops the whole
buffer if capacity exceeds 64 bytes. Clearing leaves old bytes in inaccessible
capacity. Nothing is pooled across connections. Every exchange still creates
its own request, policy and owned values. Trailer reads keep local scratch.
The line scanner, validation, limits, deadlines and order of consumption are
unchanged.

## Native measurements

The [raw rows](capacity.csv) cover buffered GET heads, ending each sequence
with `Connection: close`. The meter instruments line pushes separately from
the timed consumer, checks copy counts against the input and verifies a
buffered successor prefix. `added_B` sums increases in scratch capacity.
`entry_B` and `exit_B` measure capacity crossing the reader boundary.
Baseline scratch is local, so both are zero by construction. The trial's
final exit precedes connection teardown.

| Heads | Growths before → trial | Added capacity before → trial | Copied bytes in each |
| --- | ---: | ---: | ---: |
| 1 small | 1 → 1 | 64 → 64 | 48 |
| 64 small | 64 → 1 | 4,096 → 64 | 2,001 |
| 1 wide then 63 small | 65 → 3 | 12,224 → 8,256 | 6,104 |

The 4,096-byte padding field grows scratch to 8,192 bytes, all released
before the second read. Small heads leave 64 bytes live through dispatch and
idle time. These counters exclude the buffer descriptor, allocator overhead
and all other connection state. CPU and process memory require separate runs.

## Reproduce

From the repository root with Blood 0.0.19 (`5e13f0cd`) and Python 3.10+,
keep assertions enabled.

```sh
source env.sh
python -B -m bench.representations.lifetime.blood.build /tmp/life before after
python -B -m bench.representations.lifetime.blood.checks
python -B -m bench.representations.lifetime.blood.meter > /tmp/life/capacity.csv
cmp /tmp/life/capacity.csv bench/representations/lifetime/blood/capacity.csv
```

Both builds ran 11 native release message checks and two split-read tests.
Each padding size (16 or 4,096 bytes) covers five splits and a fully buffered
pair. The checks verify body boundaries, path selection, the successor and
first-message values after reuse. The trial also checks length and capacity
after both heads. These local checks omit sockets, full conformance, proof
revalidation and error-path instrumentation.
