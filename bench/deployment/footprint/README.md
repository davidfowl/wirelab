# Where does the C# store use memory?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Previous footprint comparison](../smallest/)

## Two interrupted runs

Keep these out of the paired results.

- [Pilot](pilot.jsonl). The second JIT stock launch with four peers and
  28 slots failed its startup socket check 100 ms after the readiness dial.
  We did not capture which count differed. The repeat saves the original
  observation and allows up to two more seconds for one listener and no
  peers. It also checks non-null Wire references against the array table
  and adds four peers at 1,024 slots to match startup and 1,000 peers.
- [First repeat](incomplete.jsonl). The second JIT stock launch with four
  peers and 1,024 slots stopped when ClrMD returned an invalid object.
  We discarded the private dump, kept the reader's rejection and restarted
  the complete schedule. The reason the heap walk failed is unknown.

Both have 19 completed launches. Neither failure establishes an HTTP error.
