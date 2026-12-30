[Buffered admission](../../../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) / [#169](https://github.com/davidfowl/wirelab/issues/169)

# Whose bytes can a stopped server return?

Two hosts share a four-byte limit. A is cancelled with two bytes charged. B continues working with two bytes charged. A producer and its pending write can both retain A's body. **Either can finish first. Neither completion by itself frees the two bytes.** After the second owner finishes and the cleanup code returns the charge, a two-byte upload fits. Three still do not.

These are logical reservations. They do not measure memory retained by an allocator, a socket or an application. The capacity and refusal policy belong to these libraries. [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) lets the sender wait for a decision before sending content. That gives the probe a way to check the balance without relying on the server's reported number.

## Replay one counterexample

1. Run the [public .NET probe](csharp/Program.cs). Give separate hosted connections the same RequestBodyBudget. Start B's handler, then have A's producer write its request bytes and return a task that can outlive the write. The transport holds the write. Cancel A.
2. Release the write. Wait for the hosted operation to report cancellation. The original producer is still pending. Try a two-byte POST with Expect. The correct reply is a final 503 without a grant. Release the producer. Check that a three-byte request is refused and a two-byte request receives 100 then 200. Finally let B return its own intact body and require four free bytes.
3. Run the [altered build](producer_control.py). Clear PendingApplication only after joining a pending write. All 18 earlier body budget checks pass. So does the order in which the producer ends first. With write completion first, the new probe receives **100 Continue** while both original charges are live. Six bytes could be held against a limit of four.

This is the `Drain → Credit → Try` witness in [Refund.tla](Refund.tla). The probe also reverses the release order and repeats both orders with A holding three bytes and no B. In that case a one-byte contender must fit while two bytes do not. A separate schedule cancels one of two equally charged handlers before either produces a response. The .NET tests use a controlled stream and explicit completion signals. Five-second guards bound the waits.

## Stop one listener over TCP

[The driver](run.py) uses the existing [multi-server adapter](../../../library/body_budget.py). It stops one listener after two separate Expect grants. The survivor is a custom host on another port in the same process. A third server accepts probes while a fourth reports the balance. A newly admitted request holds all remaining capacity until it sends its payload.

| Stopped | Surviving | Free after stop | Fixed refusal | Chunked request | Fixed grant | Free after both finish |
|---:|---:|---:|---|---|---|---:|
| 2 | 2 | 2 | 3 bytes | 503 | 2 bytes | 4 |
| 1 | 3 | 1 | 2 and 3 bytes | 503 | 1 byte | 4 |

The chunked request reserves its configured three-byte maximum. Both original uploads remain incomplete at stop. The surviving upload completes with 200 and EOF after the contender finishes. The Blood adapter checks the length and returns a constant body, so this does not establish payload identity. [Both Blood captures](blood.json) matched byte for byte. The artifact records the adapter hash and observations, without timings. The [RC3 runs](../../../../evidence/server_build/36afed90/refund/) cover C#, Blood and native Rattle. The driver checks the executable against a separate native verdict before and after capture.

[The Blood control](blood_control.py) restores every missing permit after the stopping listener joins. The previous single charged listener schedule passes both builds. With a surviving host the altered server advertises four free bytes and grants the three-byte request in both rows. The original server refuses both. The second row distinguishes a duplicated one-byte refund from a full reset. [The offline tests](test_run.py) also challenge the identities, event order, exact counts and admission decisions.

## Which checks distinguish the faults?

* [Vigil](../../../../spec/vigil/shared_refund.vigil) models two distinct owners. It rejects returning the survivor's bytes, losing the listener's refund and admitting an oversized request with a partial charge. [Replay](orders.py) translates observed values into ordered marks. It uses ordinal ticks, so the check says nothing about elapsed time.
* [Lean](Residual.lean) combines [BodyBudget.Lifetime](../../../../lean/BodyBudget.lean) with conservation for an arbitrary list of other charges. It proves the admission condition for a reachable initial balance, and shows how refusal of one extra byte followed by a successful exact fit determines the balance in the absence of intervening changes. [The proof runner](proof.py) removes each owner in turn from the admission obligation. Both altered obligations fail. A valid history, faithful completion events and a debit implementing the mathematical transition remain assumptions.
* [TLC](model.py) explored 273 distinct states with four bytes, charge pairs (3,0), (2,2) and (1,3), and one contender of size 1–4. The model separates task settlement, transport release, returning the reservation and the survivor's completion. It assumes weak fairness of each action, including eventual completion by owners. There is no finite recovery guarantee for a callback that never finishes.
* When checking only one refund and eventual recovery, both premature policies pass across 372 distinct states each. The focused (2,2) case with a two-byte contender rejects each premature credit, both incorrect grants, resetting, double credit and a leak. The model omits socket timing, parsing and atomic implementation details. Its four-byte contender is a mathematical boundary outside the adapters' three-byte per-request limit.

## Repair the release check

At 959a7f9 the [budget checker](../../../../evidence/check-body-budget.py) stopped after three controls. It expected one assignment to PendingApplication in Application.cs. Both the handler and the continuation after Early Hints now publish a task. The checker locates the operation and its own wait before changing that assignment. It builds each variant separately. The budget suite misses a forgotten continuation. The existing Early Hints suite rejects it with `Retained body released early`.

At 7c28b1b reviewer `replay151` independently reproduced the seven altered builds, the initial three-byte producer control and six trace tests. The reviewer pointed out that the generic load diagnostic covers several failures. The checker now requires an observed peak above the seven-byte load limit. The combined two-host producer schedule and adjacent one-byte test were added after review.

## Independent integration checks

At 8fceec7 reviewer `blood` reproduced nine Blood checks, seven altered
builds and the two-host reset control. Two [fresh captures](blood-integration.json)
matched each other. The event sequences matched [the earlier capture](blood.json),
but the adapter hashes differed. The cause is unresolved. Replay checks
hash syntax and consistency, without authenticating the executable.

The .NET checker caught all seven changes. A stale debit reached 15 bytes
against a limit of seven. Reviewer `review139` combined 8fceec7 with the
#162 candidate a0f5699 in a disposable checkout and reproduced all seven
controls, including a peak of 12. Both runs caught the two-byte grant after
write completion. The reviewer also reproduced the Lean and TLC results.
These observations concern charged bytes. They give no process memory bound.

## Reproduce

Use SDK 11.0.101, Blood 0.0.19, Lean 4.19.0 and the pinned TLC jar at `../scratch/tla2tools.jar` or `TLC_JAR`. Run at the repository root.

```sh
source env.sh
pkg=tests.server.admission.shared_refund
dir=tests/server/admission/shared_refund
python -m "$pkg.proof"
python -m "$pkg.model"
python -m unittest "$pkg.test_run"
python -m "$pkg.run" Blood --replay "$dir/blood.json"
dotnet run -c Release --project "$dir/csharp"
(cd tests/library/blood && blood build -o checks)
work=$(mktemp -d)
python tools/netns.py python -u evidence/check-body-budget.py
python tools/netns.py python -u evidence/check-blood-body-budget.py
python tools/netns.py python -m "$pkg.producer_control"
python tools/netns.py python -m "$pkg.blood_control"
python tools/netns.py python -m "$pkg.run" Blood --keep "$work/blood.json"
```

If the host denies network namespaces, omit the launcher and coordinate ports. These probes bind local ephemeral ports. To capture on fresh .NET and native Rattle builds after bootstrap:

```sh
dotnet build -c Release tests/library/csharp
python tools/netns.py python -m "$pkg.run" ".NET 11" --keep "$work/dotnet.json"
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python tools/netns.py python -m "$pkg.run" "Native Rattle" --keep "$work/rattle.json"
python -m "$pkg.run" "Native Rattle" --replay "$work/rattle.json"
```
