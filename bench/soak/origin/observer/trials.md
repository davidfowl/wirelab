[Observer review and archive hashes](README.md) / [Azure guide](../../../../scripts/azure/)

# RC10 trial plan

**Hold for review.** No paid dispatch is authorized here. Use the C# .NET
11.0.1 JIT private origin in [RC10](../../../../evidence/server_build/b9923a21/).
The library and the measured writer have separate source revisions. An
uninterrupted run of the library revision alone cannot cover that later
writer. Keep the [existing review](../../../../evidence/server_build/b9923a21/review/)
and the accepted allocation exception with the results.

| Input | Revision | DLL SHA-256 |
|---|---|---|
| RC10 Http11.dll | `b9923a213f3c5b19a75e137ca252a088fd195573` | `f0590cb28a7d5c2565a56f9da7619f40bfc51db21d2c9eefa4b947245635483e` |
| Revised Probe.dll | `65a2276205b3ba8774af704f70c7cc923979a944` | `639105fd56b543ed5cbb01cbb28532acb68e989905667c264e3ce70f2769b336` |
| RC9 Http11.dll | `5fcf11ef45df59f7a0766c916a72c66eeee419c3` | `4692509727c3c7092ef3f8015b56a534b3834f5af621690d5f915a6bd7dd9a78` |
| RC9 Probe.dll | same RC9 revision | `a49a7ab8b713f84dd0a502c05d34b7589c640dd751ecdc4822fd3dbc7c205074` |

The [writer manifest](../../../../evidence/server_build/b9923a21/resources/writer/measured.json)
pins build harness `d674e3e19a5e7aadfd11cd2280f4ddbe9c3af086`.
Both receipts report nginx SHA-256
`a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140`.
RC9 is the intended rehearsal fallback. [Operations #10](https://github.com/davidfowl/wirelab/issues/10)
still needs an approved production pair and the intended supervisor during
full-queue takeover and failure. A successful rehearsal cannot supply that.

## What we ran

At main `9896414db2b47db44d8e55ba693f270f177418b0`, GitHub recorded
[53114740869](https://github.com/davidfowl/wirelab/actions/runs/53114740869)
under the owner's actor ID. Archive validation, Bicep compilation and offline
checks passed. Launch, collection and teardown were skipped.

```bash
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main -f mode=rollout -f provision=false
gh run view 53114740869 -R davidfowl/wirelab --json headSha,conclusion,jobs
```

The [diagnostic commands](README.md#reproduce-without-azure) also passed
46 tests. No benchmark or strict run was launched. The two existing
rollouts have no remote driver. Their SSH overhead is inapplicable.

## Strict verification on one host

For [reproducibility #11](https://github.com/davidfowl/wirelab/issues/11),
use one clean D8s v7, IPv6 loopback, full Git history and the 13-hour lease.
Check the approved main commit and these hashes before launch. This is a
non-provisioning rehearsal. A future live run requires separate batch approval.

```bash
rc=b9923a213f3c5b19a75e137ca252a088fd195573
git merge-base --is-ancestor "$rc" HEAD
git show "$rc:verify.sh" | sha256sum
sha256sum scripts/azure/verify.sh scripts/azure/c17.sh
test "$(git rev-parse HEAD)" = "${reviewed_sha:?set the reviewed full main SHA}"
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main -f mode=verify \
  -f reviewed_sha="$reviewed_sha" -f revision="$rc" -f provision=false
```

Expected native script `373f404a65079c393436391969795825c3af74f65d30e74c4850c3f8eb7d463c`
with [guest script](../../../../scripts/azure/verify.sh)
`3a89c925c9139b896d7264cbc7c6d4f28063115c53ba92904a6ebde8921be2ce`
and [C17 check](../../../../scripts/azure/c17.sh)
`aa8be888ee6342725fe797e08d8c0d505d433114891cc7a6fdb90640d663772c`.

[Run 53174723635](https://github.com/davidfowl/wirelab/actions/runs/53174723635)
stopped at ThreadSanitizer startup with the default compiler. Keep the new
Clang 19 output from the runner and the guest's `c17.log` separately.
For release, ASan, UBSan and TSan, require the quiet socket result and
the threaded IPv6 admission result from the candidate's private loopback
namespace before counting that mode as passed. Only the IPv6 test uses
the namespace. A hosted pass leaves the guest kernel untested.
The guest checks out the candidate, installs the pinned tools, then runs
`CC=/usr/bin/clang-19 ./verify.sh native` once without resuming, splitting or skipping.
Keep the machine record, tool hashes, `Http11.dll`, `strict.sha256`, full log, exit
status and result receipt. [Repeat the identity check](../../../../evidence/server_build/b9923a21/review/#which-file-should-we-expect-on-azure)
on the collected DLL with the same measured writer archive. The preflight
predicts `72228ae8` for the guest path and requires an exact match to
the full digest. Keep the hosted `948bacd3` and distributed `f0590cb2`
results separate. An independent reviewer decides whether the combination
suffices. The previous strict failure stays on record.

### Check the collected guest result

Keep the original Actions ZIP. Take `result_sha256` from the collection
job's `Result SHA-256` line, `reviewed_sha` from the agreed controller
revision and `writer` from artifact 18345561612. Use the original
`results.tgz` in the downloaded bundle. Run the [checker](review.py)
from a checkout containing this review.

```bash
source env.sh
python3 -B -m bench.soak.origin.observer.review "$bundle/results.tgz" \
  --strict "$result_sha256" "$reviewed_sha" "$writer"
```

A failed native run can still produce the expected DLL. The checker
requires both zero exits and matches the machine record, C17 checks,
native toolchain, Rattle comparison, live trailer results and final Lean
output before comparing the DLL with the frozen writer. It reports the
guest compiler and TSan archive digests for the reviewer. Keep changes
in tool versions and output formats under review.

These are consistency checks on selected records. Inspect the full log,
the three script hashes, the uninterrupted run and teardown independently.
A partial transcript can contain all the selected lines. No archive alone
shows that the workflow launched or that Azure released its resources.
The [original failure](README.md#restore-the-six-files-privately) still
belongs in the record.

## Review a separate RC12 verification

Use this section only for [RC12](../../../../evidence/server_build/d51511ae/).
The RC10 commands above, its writer and its fallback do not apply.
The [previous Azure run](https://github.com/davidfowl/wirelab/actions/runs/53194928517)
produced the expected RC10 library and still failed the quiet connection
control. A matching library alone cannot clear verification.

For a separately authorized uninterrupted run, retain the collection
digest, original results, guest log and teardown receipt. Set
`reviewed_sha` to the reviewed **controller** commit from dispatch and
`load_zip` to the original [load archive 18424282607](https://github.com/davidfowl/wirelab/actions/runs/53197671485/artifacts/18424282607).
Run this offline from the review checkout with .NET 11.0.101.

```bash
source env.sh
python3 -B -m bench.soak.origin.observer.review "$bundle/results.tgz" \
  --strict-rc12 "${result_sha256:?}" "${reviewed_sha:?}" "${load_zip:?}"
```

| RC12 input | Expected identity |
|---|---|
| Candidate | `d51511ae8699eb29d245fb567d4023be4c765568` |
| Candidate `verify.sh` | `b055d864fec7acbe3a8f974e6a52cd687369d75cd0c6ccd0319d9bf16a14e4ce` |
| Load ZIP | `c9e1e99f5d1e491fb73fd7af729dd64a90eabc03e5d1f37392ce401e260fc245` |
| Archived library | `96fc480d2432004520f8e230972efe879f58d1cca35acbc344af55e514e9dc91` |
| [Predicted guest library](https://github.com/davidfowl/wirelab/issues/11#issuecomment-8296256561) | `ede806929963be0dd44f4549725c963eb15309013426c03431c55c71a42045e2` |

The reader checks all four C17 results and the native milestones. It
also requires the upload pool check, both reply deadline messages,
a positive Native AOT launch count, the live and store examples in each
language and both quiet-worker controls. The Rattle quiet control uses rustc and carries no native
verdict. The [managed comparison](../../../../evidence/server_build/b9923a21/review/Compare.cs)
reads both libraries as data. A different digest stops the review.

Check the full log and the controller's `scripts/azure/verify.sh` and
`scripts/azure/c17.sh` against the reviewed commit. Confirm the run
was uninterrupted and the lease was released independently. This
command cannot grant release approval.

## Separate-host service trials

[Performance #9](https://github.com/davidfowl/wirelab/issues/9) needs a
separate driver. Use two fresh D4s v7 machines per run. Keep the original
four-vCPU, 512 MiB, no-swap origin leaf, 96 MiB managed heap, nginx limit
56, 64 origin slots and 32 MiB upload credit. Plan the sequence
**100, 200, 200, 100, 100, 200** requests/s, 20 continuous 30-second
windows per run. This gives three fresh trials per tier. No retries.
400/s is a separate stress observation and is excluded from this batch.

**Missing prerequisite — clock calibration.** Neither rollout measured
two simultaneous monotonic clocks. There is no defensible numeric input
yet. Before any paid load trial, have the reviewer accept an independent
timing source and bounds valid for this VM generation and clock configuration.

1. For each host, bracket timestamp reads against an independent reference
   with known uncertainty. Retain the raw pairs, clock source, resolution,
   synchronization state and a justified maximum rate error over setup,
   600 seconds of traffic and recovery. Check for pauses and clock steps.
   A past maximum, nominal resolution or NTP offset alone cannot guarantee
   a future rate bound. Require evidence that the chosen limits apply to
   each fresh pair.
2. For fractional rate bounds `a` (origin) and `b` (driver) versus the same
   reference, with `b < 1`, a conservative relative rate in ppb is
   `ceil(10^9 × (a+b)/(1−b))`. Sum worst-case timestamp errors in common
   units, including reference uncertainty, quantization and bracketing,
   then round outward to whole ns. Retain the calculation. Never tune
   these inputs against a passing CPU score.
3. The [exchange](../clock.py) bounds transit separately without assuming
   symmetry. Reject missing calibration or overlapping windows. Replay
   both the [trial and application checks](../split/) against the exact
   archive. Include every missed turn and inconclusive CPU window.

Use the [clock calculation](../split/#which-clock-limits-go-into-a-service-trial)
before dispatch. Save its input digest, `drift_ppb` and `error_ns`. After
collection, compare the same inputs with the retained plan and receipt.
Arithmetic agreement alone cannot qualify either clock.

After review the **preflight only** command for each proposed rate is

```bash
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main -f mode=load -f provision=false \
  -f rate="${rate:?}" -f drift_ppb="${drift_ppb:?}" -f error_ns="${error_ns:?}"
```

For each run keep the launch SKU and guest CPU/kernel, driver identity,
`transport.json`, `ssh.time`, `driver.stderr`, nginx route, original plan,
traffic, samples and both scores. [SSH timing](../../../../scripts/azure/pair.py)
measures the forwarding client's user and system CPU. Report their sum
and elapsed time separately from remote driver CPU. Elapsed time includes
the trial. Remote sshd CPU and added tunnel latency remain unmeasured.
Keep forwarding delay in the end-to-end result.

## Stop conditions

Agree with David on modes, attempts, UTC end and stops before any spending.
Confirm the exact main SHA, owner session, generation, dedicated group and
clean sweep. Run serially. Keep failed evidence. Stop on a changed SHA,
missing receipt, unexplained failure or incomplete teardown. Resume watching
the existing run ID after a disconnect. Require launch and collection,
verified empty group and no lease. The budget alerts do not cap spending.
Only the reviewer can approve a release.
