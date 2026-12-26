# Request field costs

The probe uses the library at 95e1c67 with a temporary partial Wire class.
From the checkout root on the benchmark host with .NET 11.0.101, run

```sh
source env.sh
python bench/representations/wire/fields/run.py
python bench/representations/wire/fields/run.py report
```

The first run rebuilds three copies under ../scratch/wire/fields/cpu and writes
samples.csv and codegen.csv. The second only reads samples. Builds use cores 2
and 3, Release and AllowUnsafeBlocks=false. All measurements share the timing
lock on core 4 with tiering disabled and DOTNET_PROCESSOR_COUNT=1. FullOpts
listings from separate processes stay in each copy's assembly.txt.

GET and POST pass complete lines to Field after the line reader checks octets
(Server.cs). Host and Content-Length model the common protocol fields. The probe
separately calls ProtocolName on the name alone and HeaderProjection.Match on
a registered projection, then Field on the complete line. The component times
overlap and cannot be added. The field result includes the key, decoded value
and selection bit. Numeric parsing, authority checks, storage in the request,
I/O and application dispatch are outside this probe.

- **baseline** uses the unchanged library.
- **literal** accepts exact Host and Content-Length spellings before the same
  case-insensitive check. Lowercase and mixed case still take that check.
- **project** tries the projection before checking unknown names against
  TokenBytes. A match implies a valid token because HeaderProjection.Select
  checks registered names at registration and Match requires ASCII equality
  ignoring case. Unmatched unknown names still go through TokenBytes. Both
  trials preserve the protocol lookup and value ownership.

A four-name projection places X-Trace last in registration order and uses
equal-length alternatives. Ordinary and type use no projection. Each run
checks the full expected output, warms each case with 8192 iterations, then
records elapsed ns, process CPU ns and allocated thread bytes for 2,097,152
calls with a checked checksum. Six process orders give each variant every
position twice. Repeated identical fields favor branch prediction. These
timings cannot establish a server speedup or retained-memory savings.

The report prints bytes/call and a CPU,wall pair in ns/call for each build.
CPU divides total process time by all six samples' calls. Wall uses the
median of the six per-call times. Other work ran concurrently on this host.
Treat movement in unchanged cases as a noise check.

In the x64 FullOpts listing, Field calls ProtocolName and Match. The isolated
MatchLoop inlines Match and still calls the byte/UTF-16 case-insensitive
comparison. ProtocolName calls the byte/byte comparison after a length switch.
The literal trial adds a 32-bit comparison for Host and two overlapping
64-bit comparisons for Content-Length, preserving the fallback. That grows
the classifier from 433 to 488 bytes while Field stays at 923 bytes.

## Decision

The final two report columns give the median within-round CPU percentage
change against baseline for literal and project, with the count of wins.
All 414 samples agreed on outputs and bytes per call for their case.

Exact Content-Length is worth a separate request-level trial. Its protocol
lookup cost 69.35 → 12.36 ns CPU per call. The unselected field took
94.91 → 37.67 ns CPU, with a median paired change of −58.7% and all six
pairs faster. Lowercase content-length cost 11.7% more by paired median.
The literal trial also slowed ordinary X-Trace by 6.3% in paired median,
with all six pairs slower. Host lookup fell from 34.84 to 15.28 ns CPU,
but full Host fields were noisy. Compare realistic spelling mixes and
ordinary handlers before shipping any shortcut.

The project trial grew Field by six bytes. Its selected X-Trace field won
only three pairs whether selected alone or last of four. Keep the existing
validation order. For a miss across four equal-width names, baseline Match
alone took 108.81 ns CPU, against 173.10 ns for Field. A registration-time
index could be tested for larger selections. Measure its retained cost too.

Neither change saved allocations. All lookups, ignored fields and
unselected Content-Length used 0 B/call. Host and selected X-Trace each
used 32 B, against 72 B for an ordinary X-Trace needing a normalized name.
