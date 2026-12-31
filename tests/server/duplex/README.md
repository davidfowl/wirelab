[Duplex responses](../../../spec/DUPLEX-RESPONSE.md) · [Blood source](../../../src/blood/duplex.blood)

# When can the producer finish a reply?

The handler must finish the input, reads and writes must stay successful
and the producer must succeed. [Lean](../../../lean/BloodDuplex.lean)
checks all 16 combinations against the decoded Blood decision.
A correct truth table still leaves a question. Does the caller use it?

[RC9 failed that check](../../../evidence/server_build/5fcf11ef/#why-did-the-blood-proof-check-stop).
The old observer expected the caller to negate the result immediately.
Since [#436](https://github.com/davidfowl/wirelab/commit/fcf922e4) the
caller saves it first. Only a complete response with an empty tail
clears the partial write flag. Both paths must reload the saved decision.

| Observation | Next check |
|---|---|
| Incomplete | Take the failure branch without consulting cancellation. |
| Complete | Check cancellation. If cancelled, take the same failure branch. |
| Complete and still active | Compare the clock with the deadline. Equality is already too late. |

The [observer](blood/proof.py) compares the caller with a
[reviewed sequence](blood/terminal.template) before optimization.
It permits consistent temporary and block renumbering. It checks the
same byte is saved and read twice, and binds the failure edge to a call
to the failure routine. It trusts the compiler's IR export, flag values,
field layout, runtime and clock. It cannot establish the eventual socket
write or the behavior of optimized code.

From the repository root with the pinned tools, run the offline
[branch controls](blood/test_proof.py), export fresh IR and run the
existing altered server on isolated Linux loopback.

```sh
python3 -B -m unittest tests.server.duplex.blood.test_proof
python3 -B -m tests.server.duplex.blood.proof
python3 -B tools/netns.py python3 -B -m tests.server.duplex.blood.mutation
```
