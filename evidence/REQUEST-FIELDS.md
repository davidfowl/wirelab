# What if the method is right and the caller is wrong?

Our direct clients add Host and Connection. With a 100-field budget, a
GET without content has room for 98 caller fields. An empty POST has room
for **97** because these clients generate Content-Length even for zero bytes.
RFC 9110 [§8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6)
recommends sending the length in this case. The numeric limit is a local
choice under [§5.4](https://www.rfc-editor.org/rfc/rfc9110#section-5.4).
The blank line consumes two octets but no field slot.

## Reproduce

From the project directory with the native tools and builds available, run

```sh
source env.sh
python -u evidence/check-native-grant.py --framing
python -u evidence/check-request-fields.py
RATTLE_EXE=src/rattle/bazel-bin/wire python -u -m tests.client.request_checks
```

The [native controls](native-framing.log) change each boundary in
[request_fields](../src/rattle/framing/src/lib.rt). Rattle rejects accepting
98 caller fields with a generated length and rejecting 98 without one.
The 100-field policy does not claim to prevent any specific CVE.

[Lean](../lean/RequestOnce.lean) first counts the actual encoded bytes
including CRLFs, then relates the slot rule and byte limits to the
[raw-line parser](../lean/SectionWire.lean). For any nonempty legal raw
lines and any suffix, the parser recovers those lines with exactly that
suffix if and only if the modeled checks pass. This counts the request
line separately from the 100 fields.

[The IL proof](../lean/RequestFieldsIL.lean) interprets the .NET 11 Release
method, compares it to the translated native Rattle clauses, and uses that
result in the parser theorem. The claim applies to representable counts
and canonical Boolean inputs. It assumes that the input count and presence
flag describe the emitted lines. Decimal formatting, the contents of the
lines, the complete async caller, library calls, JIT and GC remain outside
this theorem. Blood participates in the wire checks for this rule.

## Two ways to send 101 fields

| Deliberate change to C# | Method proof | Additional observation |
|---|---|---|
| Change the generated-length cutoff from 97 to 98 | Lean rejects the new IL | The peer receives 101 fields |
| Pass false even when a length will be added | Same IL, proof passes | The peer again receives 101 fields |

The second change motivated [a separate check](check-request-fields.py).
It inspects the Release caller's argument count arithmetic, the local
used by both the call and the branch around the length field, selected
literals, and incoming jumps. It catches the changed flag. This narrow
structural check relies on reflection and the instruction decoder. It
does not verify all paths through the async state machine.
[Recorded proof and mutation results](request-fields.log).

[Transport tests](../tests/client/request_checks.py) independently construct the exact
request bytes and exercise both sides of each limit. A listening socket
also checks that rejected inputs never connect. A second matrix runs each
client against each direct server. No external target is involved.

## Staged native run

[All nine pairings](request-matrix.log) completed six exchanges each.
Each client also passed 11 exact successful exchanges, two response
refusals and 42 pre-connect input refusals. The 16 MiB body and 65,536
octet head were separate tests. These exchanges exercise the staged
binaries, independently of the earlier complete-suite logs.

The [Rattle build](request-rattle.log) replayed the framing library and
wire program actions from the audited Bazel plan with the changed sources.
It reused the built grant, chain, line and standard libraries. The other
two clients have separate [Blood](request-blood-repeat.log) and
[.NET](request-dotnet-repeat.log) repeat-build records. Reproduction on
another host and end-to-end verification remain open.

## Why two Blood hashes?

[Five fresh roots](request-blood-order.log) held identical source bytes.
Running `blood build -o wire` first produced 532,696 bytes (76a07cec).
Running either `blood check` or `blood lint` first produced 532,632
bytes (6b63beca). Running both gave the same smaller file, even with
the new source copied last. The ELF .text sizes differed by 64 bytes.
Both executables passed the matrix above, with identical test output.
This experiment isolates a build-history dependency on this toolchain.
It does not establish the compiler mechanism or semantic equivalence.

Run `python evidence/check-blood-order.py` to repeat it. The suite uses
`python evidence/check-blood-repeat.py --install` to build twice in fresh
roots, compare bytes and install the build-first artifact.

## Can a proved native client send the extra field?

Page 47 of the [walkthrough](../walkthrough.html) replays a separate
native experiment. To repeat it after building the original native wire
program, run `python -u evidence/check-request-weak.py` from the project
directory with `env.sh` loaded. The [driver](check-request-weak.py) works
in a temporary directory. It reuses the other three libraries and the
toolchain from the audited action graph. It changes no shipped contract.

1. Keep the original contract. Change the sender so 98 caller fields
   always fit. Rattle refuses to produce a framing theorem and reports
   the failed obligation for 98 fields plus a generated length.
2. Keep that faulty body. Remove only the requirement to reject this
   combination. The two framing body artifacts have identical hashes.
   Their contract artifacts differ. Rattle now issues the framing theorem
   and typing result.
3. [Lean](../lean/RequestWeak.lean) checks the clauses extracted from
   the actual sources. For every count, Boolean flag and result, the
   weakened relation says either the result is the right one or the
   input is exactly the missing case. At that input every result is
   unconstrained, including both refusal and acceptance. The always-fit
   decision through 98 therefore satisfies all remaining clauses.

The [recorded run](request-weak.log) separates the native proof, the wire
verdict and the observation at a local TCP peer. The peer checks every
request byte before returning a synthetic 431. The production candidate
still uses the strong rule. This is an experiment in specification
adequacy for a local limit, with no claim of a protocol vulnerability.
