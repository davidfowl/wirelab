# Can the next owner leave the stack before the last one returns?

[Dispatch.tla](Dispatch.tla) models the protected bottom of the due
stack in [the grouped Blood listener](../group.py). Run the five
checks with the pinned TLC 2.19 jar.

```sh
TLC_JAR=/path/to/tla2tools.jar python -B -m bench.blood.drain_dispatch.model.model
```

* `Pop` corresponds to `pop_ready`. For two or three held returns,
  pop the last element, store its actual place and start a new
  ten-millisecond window. The model tracks the previous place
  independently from the marker used for the table lookup.
* `Publish` puts an ordinary or closing seat back in the table.
  Before that, even a worker that already won a claim has no
  visible drain. A departure and successful refill form one step.
* `FirstRead` and `SecondRead` model the separate seat and drain
  lookups in `keep_watch`, allowing publication between them.
  A failed first lookup can stutter. `grant` is `release_one`.

TLC checked 1,264 distinct states. Within the window, another
protected pop cannot occur while its immediate predecessor is
still working or is the visible draining owner. This claim is
about the next **pop**, not about the arrival or reply time.

| Required counterexample | Schedule |
| --- | --- |
| Omit the gate | Pop 5, observe no drain while 5 is working, pop 2. |
| Save the stack index | Pop 7, look up seat 3, pop 5 while 7 is working. |
| Check the drain first | Pop 5, see no drain, publish closing seat 5, see its occupied seat, pop 2. |
| Correct gate at timeout | Pop 5, advance ten ticks without publication, see no drain, pop 2. |

The watch owns one fixed group. Assume full occupancy, normal
operation, no handback, no group or guest expiry and no other work
above the protected prefix. Clock ticks stand for milliseconds
since the last pop and saturate at ten. Table observations are
atomic individually. A published seat does not leave again except
through modeled refill. The model abstracts claim acquisition,
acceptance, transport and scheduling. It does not establish which
interleaving a native run took.

Under weak fairness of each step the finite group empties, its
workers return and its drain clears. This assumes enabled clock,
watch, publication and refill actions eventually run. It gives
no starvation or latency guarantee for the server.
