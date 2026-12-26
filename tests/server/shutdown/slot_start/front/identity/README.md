# Does Serve receive the accepting worker's slot?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) compares
passing the worker index and idle slot explicitly with capturing both in a
local function. The [disposable build](run.py) applies the same
[`lift` transform](../variants.py) used by the timing experiment. The
observer and controls run separately from those measurements.

Four workers register their slots. At accept, the observer associates
the returned socket object with the worker index. At entry to Serve it
checks both arguments against that independent record. A barrier holds
each worker until all four enter. Two waves force every worker to accept
a second connection, independent of which client reaches which worker.

The first wave always serves four GETs. The second wave uses one of four
modes per process.

| Mode | Index mismatches | Slot mismatches | Second-wave GET replies |
| --- | ---: | ---: | ---: |
| Normal | 0 | 0 | 4 |
| Next worker's index | 4 | 0 | 0 |
| Next worker's slot | 0 | 4 | 0 |
| Next worker's pair | 4 | 4 | 0 |

The last control would fool a check that compared only the two arguments
to each other. In the three controls the observer stops the altered call
before admission. Those peers send no bytes and must receive EOF. Each
served connection must release the same peer and slot, and each listener
must drain. A timeout fails the probe. This checks the handoff in a test
build, leaving the allocation and latency measurements to the
[separate driver](../registration.py).

From the repository root on .NET 11, run

```sh
source env.sh
python -B -m tests.server.shutdown.slot_start.front.identity.run
```
