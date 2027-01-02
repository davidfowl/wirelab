# Run WireLab tests on disposable Azure VMs

Open [Azure end-to-end tests](https://github.com/davidfowl/wirelab/actions/workflows/azure-tests.yml),
choose **Run workflow** on `main` and leave **Create billable Azure resources**
unchecked. This checks the inputs, downloads any required archives, verifies
their digests and runs the offline tests. It needs no Azure account.

| Mode | What runs when enabled | Machines | Lease including setup |
|---|---|---|---|
| `verify` | One uninterrupted `./verify.sh native` at the dispatch commit or a full ancestor SHA | 1 × D8s v5 | 13 h |
| `rollout` | Rehearse a C# version change and rollback under traffic, then replay the receipts | 1 × D4s v5 | 2 h |
| `load` | One 10-minute C# trial behind nginx and independent replay | 2 × D4s v5 | 2 h |
| `benchmark` | One comparison, profile or soak on the dispatch commit | 1 × D4s v5 | 8 h |
| `candidate` | Build two copies per language at a full ancestor SHA, compare and exercise them | 1 × D4s v5 | 8 h |
| `qualification` | Busy clients and shared upload limits on the dispatch commit | 1 × D4s v5 | 2 h |
| `recovery` | One C# resource check against a reviewed application archive | 1 × D4s v5 | 2 h |

Only a fresh manual dispatch by `davidfowl` on `main` can provision. A push
or a PR cannot start a trial through these workflows. The preflight compiles
[trial.bicep](trial.bicep) with `az bicep build` without signing in to Azure.
The live job uses one incremental group deployment per lease. Python owns
the lease, artifact checks, guest commands, result collection and teardown.
Only the bootstrap public key enters the deployment. Per-blob URLs stay
outside the template and deployment history.

The table shows the default VM generation. Set the optional repository
variable `WIRELAB_VM_GENERATION` to `v7` to select D4s v7 and D8s v7 instead.
Check regional availability, quota and cost first. Keep measurements from
different generations separate.

## Choose a workload

The [workflow](../../.github/workflows/azure-tests.yml) runs fast offline checks,
provisions a VM, collects results and tears down the group. The guest runs the
workload. A preflight alone supplies no test results. If Azure is unavailable,
leave the trial pending. The service uses a single lease, so run each machine
or server in a fresh dispatch. Wait for cleanup between launches.

| Mode | `workload` | Input and output |
|---|---|---|
| `benchmark` | `compare`, `sendfile`, `profile` | One machine each. Compare the same servers within each round. Profile keeps native Rattle and rustc separate. |
| `benchmark` | `collect` | Three short rounds of the comparison, then every server once more under perf. [What it records](../../bench/scale/README.md#what-does-each-run-record). Use it to explain a difference, not to measure one. |
| `benchmark` | `nightly-csharp`, `nightly-blood` | The short mixed workload, 20 periods of 30 seconds. C# uses JIT. These are manual to avoid scheduling Azure spending. |
| `benchmark` | `soak-<server>-<duration>` | Choose `csharp` (JIT), `aot`, `blood`, `rattle` (native), `kestrel` or `go` and `1h`, `4h` or `5h`. One process writes `periods.csv`. |
| `recovery` | `half`, `mixed`, `waiter`, `recovery` | Set `revision` to the full recorded C# commit. Half and mixed offer 100/s and 200/s with a local driver. Exit 3 from that observer means complete local evidence only. |
| `rollout` | `default`, `supervised`, `download`, `backlog`, `nginx`, `rc11` | Use RC9 and the RC10 writer, or choose `rc11` for the original RC10 and RC11. RSS diagnostics need the default pair. |
| `rollout` | `rc12` | RC11 → RC12 → fresh RC11. Leave `revision` and `rollout_rss_sha` blank. [Review this rehearsal](#review-the-rc12-rehearsal). |
| `rollout` | `managed-rc12`, `queue-rc12` | [Managed RC11 → RC12 → fresh RC11](../origin/#rehearse-rc12-under-systemd) under paced traffic or with a full rollback queue. Requires `reviewed_sha` and D4s v7. |
| `rollout` | `units`, `managed`, `queue` | [Managed C# origins](../origin/). Check two RC10 services, exercise the RC9 → RC10 writer → RC9 pair for 720 seconds, or interrupt rollback at full private queue depth. |
| `verify`, `qualification`, `candidate`, `load` | `default` | Set `revision` for a candidate build. Verify accepts an optional revision. Load accepts an optional reviewed C# revision and requires clock bounds. Qualification tests Rattle compatibility only. |

For resource comparisons, hold the workload and VM generation fixed.
The `managed` trial offers 200 requests/s. Compare each generation’s
CPU time, peak memory charge, descriptors, pressure events and recovery
alongside the checked request counts. The separate `queue` trial tests
all 64 active slots and 1,024 waiting connections. Neither replaces the
separate-host service trials. Keep the raw records under `service/`
even on failure. The two historical ZIP exceptions do not apply.

These examples check inputs without leasing a VM.

```bash
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main -f mode=benchmark -f workload=soak-aot-4h
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main -f mode=qualification
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main -f mode=recovery -f workload=half -f revision="${candidate:?}"
```

The candidate guest checks both builds, upload limits, load applications,
cross-language pairs and the compiled writer. It returns six ZIPs and their
digests under `archives/` in the result. Keep the outer Actions artifact
and the guest receipt. Review the complete candidate before accepting any
measurement. Rebuilds on independent machines need independent dispatches.

For recovery or load from a new Azure candidate, retain the reviewed kit
`dotnet.json`, the inner `load-dotnet.zip` manifest `soak.json` as
`load/dotnet.json`, and the independently reviewed nginx entry under
`interop/SHA256SUMS` in the usual candidate directory. Record the outer
GitHub run and artifact IDs, the **inner** ZIP length and SHA-256, and
the **outer** Actions ZIP SHA-256 in the `archives.csv` columns
`name,run,artifact,bytes,sha256,container_sha256`. The row name is
`load-dotnet.zip`. Existing direct ZIP records omit the last column.
The preflight checks both digests and the candidate receipt before spending.
The guest verifies the application and proxy again. Recovery uses reviewed
archives and the default pool settings. Ad hoc probe builds and pool
overrides from the old workflow are outside this release profile.

## Access and cost controls

Require approval for all outside contributors' fork workflows. Review changes
to every workflow and any code it runs before merging. The environment
credential trusts jobs on the allowed branch, including scheduled cleanup.
An edited workflow on main can use that identity independently of the
provisioning switch. A budget alert does not stop spending.

For a disconnected sandbox, keep `WIRELAB_AZURE_ENABLED=false`. After verifying
the group has no resources or lease and no run is active, remove the app's
`wirelab-azure` federated credential and the `WIRELAB_AZURE_CLIENT_ID` variable.
This stops new OIDC sign-ins and skips the sweep. Previously issued tokens
may remain valid until expiry. To reconnect, review main, restore only that
credential and variable and run the empty-group sweep before enabling tests.
Keep the existing group, budget, app and scoped roles.

## Test hosts

A GitHub runner starts the test and collects the result. The guest continues
across runner time limits. Each VM uses Ubuntu 24.04 and a 128 GiB OS disk.
The VMs have private addresses, outbound NAT and no Azure identity.
The load driver connects through an SSH reverse tunnel to nginx on origin
loopback. Its traffic includes forwarding overhead. The C# process gets
four vCPUs and 512 MiB with swap disabled. nginx and observers share the
host outside that limit.

## One-time setup

1. Protect `main` and restrict who can write to the repository. Under
   **Settings → Environments**, create `wirelab-azure`. In **Deployment
   branches and tags**, choose selected branches and add only the branch
   `main`. Leave timers and reviewer gates off so collection and cleanup
   can run unattended. Anyone who can change trusted workflows on main
   could use the Azure role.
2. In a region with eight available vCPUs in the selected Dsv family, create an
   **empty, dedicated** resource group. Reserve the name `wirelab-testing`
   for these jobs. Choose a region that offers both VM sizes. Set a budget
   alert. VM time, disks, NAT, IP addresses and storage can incur charges.
   The lease is a cleanup deadline, not a billing cap.
3. Give one Entra application access to that group through GitHub OIDC.
   The following Bash example assumes authenticated Azure and GitHub CLIs,
   permission to register providers, create applications and assign roles,
   and the default GitHub subject format. Check the selected
   subscription and the OIDC subject before running it.

```bash
set -euo pipefail
az account show --query '{name:name,id:id}' -o table
repo=davidfowl/wirelab
group=wirelab-testing
region=eastus2
[[ $(az group exists -n "$group") == false ]] || exit 1
for provider in Microsoft.Compute Microsoft.Network Microsoft.Storage Microsoft.DevTestLab; do
  az provider register --namespace "$provider" --wait
done
scope=$(az group create -n "$group" -l "$region" --tags wirelabSandbox="$repo" --query id -o tsv)
app=$(az ad app create --display-name wirelab-azure --query appId -o tsv)
principal=$(az ad sp create --id "$app" --query id -o tsv)
prefix=$(gh api "repos/$repo/actions/oidc/customization/sub" --jq 'select(.use_default) | .sub_claim_prefix // empty')
[[ -n "$prefix" ]] || exit 1
subject="$prefix:environment:wirelab-azure"
az ad app federated-credential create --id "$app" --parameters "$(
  jq -nc --arg subject "$subject" '{
    name:"wirelab-azure", issuer:"https://token.actions.githubusercontent.com",
    subject:$subject, audiences:["api://AzureADTokenExchange"]
  }'
)"
for role in Contributor 'Storage Blob Data Contributor'; do
  az role assignment create --assignee-object-id "$principal" --assignee-principal-type ServicePrincipal \
    --role "$role" --scope "$scope" -o none
done
gh variable set WIRELAB_AZURE_TENANT_ID -R "$repo" --body "$(az account show --query tenantId -o tsv)"
gh variable set WIRELAB_AZURE_SUBSCRIPTION_ID -R "$repo" --body "$(az account show --query id -o tsv)"
gh variable set WIRELAB_AZURE_CLIENT_ID -R "$repo" --body "$app"
```

If GitHub uses immutable IDs or a custom subject, use the exact subject
for this environment in the federated credential. An Azure login error
about no matching federated identity shows the presented subject. Keep
the issuer and audience above. No client secret or publish profile is needed.
Use **repository Actions variables** for the four required values and the optional VM generation.

4. Once role assignments propagate, run [Sweep expired Azure tests](https://github.com/davidfowl/wirelab/actions/workflows/azure-cleanup.yml)
   manually on main. Check that it actually ran and printed `Group is empty.`
   before enabling provisioning.

```bash
gh variable set WIRELAB_AZURE_ENABLED -R davidfowl/wirelab --body true
```

## Run and interpret a test

Check **Create billable Azure resources** only for a live run. Use a fresh
dispatch for each trial. Only one live run can hold the group at a time.
For example, these commands run a free Azure preflight and then a **paid**
rollout rehearsal.

```bash
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main -f mode=rollout
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main -f mode=rollout -f provision=true
```

For an owner-approved Dsv7 batch, supply `reviewed_sha` on **both** the
preflight and the live dispatch. Set it to the full main commit the reviewer
checked. Preflight and launch each reject a different dispatch SHA or
generation before reserving a lease. This input is optional for general
use. It does not select the candidate or authorize a paid run.

For [RC10 strict verification](../../bench/soak/origin/observer/trials.md#strict-verification-on-one-host)
set `revision` to the frozen library commit. Compare the three script hashes
in the preflight with the reviewed plan. The Azure guest runs the candidate’s
C17 quiet socket and threaded IPv6 admission tests with Clang 19 in release
mode and under ASan, UBSan and TSan. It saves `c17.log` before building
Rattle. Any failure stops setup. For RC10, a successful strict build is
compared with the measured writer on that VM.

The guest checks that the verification user can read the locked Blood
commit before running the full native suite with `CC=/usr/bin/clang-19`.
Check `strict.sha256` against the attached `Http11.dll` in the result
directory. A late failure can leave both files. Check the receipt, native
exit and full log as well. A successful native exit without the library
fails collection on the guest.

By default, load and rollout require the [RC10](../../evidence/server_build/b9923a21/resources/archives.csv)
writer archive. The default rollout also needs [RC9](../../evidence/server_build/5fcf11ef/archives.csv).
Both GitHub artifacts expire on 30 January 2027. If unavailable, restore
reviewed inputs and update the manifests before running. A missing archive
or digest mismatch stops provisioning. The guest also checks nginx.

For load, supply independently justified positive integer bounds for
`drift_ppb` and `error_ns` following the [split driver protocol](../../bench/soak/origin/split/).
Use 100 or 200 requests/s for service trials and 400 for stress.
A successful stress run means the observation was collected. It never
qualifies a service tier. Keep three fresh trials per tier for review.
The rollback rehearsal uses RC9 as a stand-in. It does not qualify a
production deployment system. Each release gate still needs review.

Download `azure-<mode>-<run ID>` within 30 days for candidate, benchmark,
recovery and rollout, or within 14 days for the other modes. Inspect
`results.tgz` for the receipt, machine details, logs and workload records.
Treat all Actions artifacts and logs as public. Use only public test inputs.
A failed guest can still return diagnostics. No receipt means no result.

For load, the controller checks both VM sizes against the selected generation
after deployment. The guest records the matched sizes in `load-hosts.json`.
Use the [transport report](../../bench/soak/origin/split/#what-did-the-tunnel-cost)
with the original `results.tgz` and collection digest. Keep forwarding CPU
separate from application and driver CPU.

## Review the RC12 rehearsal

The [driver](../../evidence/server_build/d51511ae/rollout/run.py) offers
200 requests per second for 720 seconds behind nginx. It switches to RC12
after 30 seconds and back to a new RC11 process after 660 seconds.
RC11 is a rehearsal partner. Choosing it here does not approve a production
fallback. This exercises the switch under load on one VM. The managed
service and separate-host performance decisions stay open.

For a no-cost preflight, set `reviewed_sha` to the full main commit
you reviewed. The workflow checks both [RC11](../../evidence/server_build/d994cb7c/archives.csv)
and [RC12](../../evidence/server_build/d51511ae/archives.csv) load ZIPs.

```bash
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main -f mode=rollout -f workload=rc12 -f reviewed_sha="${reviewed_sha:?}" -f provision=false
```

After a separately approved live run, verify the collected artifact and
`results.tgz` digests. From the reviewed checkout, point `results` at the
extracted guest directory. The outer receipt identifies the harness.
The machine record binds the two revisions and both archive hashes to
the workload. The checker recomputes the 24 windows, nginx attempts,
per-process outcomes and retirement trace from the recorded observations.

```bash
python3 -B -m evidence.server_build.d51511ae.rollout.replay "${results:?}" "${reviewed_sha:?}"
```

Keep any failed bundle with its original status. A successful replay
still requires independent review and a cleanup check.

## Check teardown

After success, failure or cancellation check the teardown job and the group.
An empty list and no `wirelabLease` tag confirm cleanup.

```bash
az resource list -g wirelab-testing --query '[].{name:name,type:type}' -o json
az group show -n wirelab-testing --query tags -o json
```

The group and app remain for reuse. ARM deployment history remains visible
after teardown. Cleanup waits for a terminal deployment state before deleting
resources. If the deployment outlasts cleanup retries, the lease stays in place
for the next sweep. The workflow only deletes resources
matching a leased run's exact names, types and IDs. Unknown resources
require manual review. A cancellation or outage can interrupt teardown.
An independent sweep runs twice an hour while the client ID is configured.
It leaves active leases alone. Azure VM auto-shutdown backs up compute
deallocation once its schedule is installed. Disks, storage and networking
can still cost money until deleted.

If cleanup fails, inspect the dedicated group in Azure immediately.
Stop and deallocate any stranded test VMs, then remove the remaining
confirmed test resources or rerun the sweep after expiry. Disable new runs
by setting `WIRELAB_AZURE_ENABLED` to `false`. Keep the identity, environment
and ID variables until cleanup is verified. To retire the setup, then
remove the ID variables, dedicated group and app registration.

## Rollout RSS diagnostics

For a diagnostic run, select `rollout` and set `rollout_rss_sha` to the
full reviewed main commit. Leave the field empty for ordinary trials. The
diagnostic requires D4s v7 and the exact dispatch SHA. A mismatch stops
before leasing resources. First check without provisioning.

```bash
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main \
  -f mode=rollout -f rollout_rss_sha="${reviewed_sha:?}" -f provision=false
```

Only a separately approved paid batch can launch the VM. The [observer](../../bench/soak/origin/observer/)
records RSS from `smaps_rollup` and monotonic start and end times in the
`rollup` field of each process reading in `report.json`. Both identity
checks and the original release guard stay in force. A missing read fails
the diagnostic. A successful replay adds `rollup.json` in generation order
(first RC9, RC10 writer, fresh RC9). Expect 6, 29 and 6 snapshots. Keep the
raw report even when replay fails. These snapshots cannot establish an
exact lifetime peak.

## Replay the second timing stream

The default load profile runs the original pair alone. To request the
extra timing diagnostic, specify `-f load_witness_sha="$reviewed_sha"`
on a reviewed D4s v7 load dispatch. The preflight checks the full main
commit, mode, generation, and both independent clock bounds. An ordinary
`reviewed_sha` alone leaves the observer off. Keep the two profiles
separate. Even a clean diagnostic needs separate release review.

In diagnostic mode the load guest starts a [clock observer](../../bench/soak/origin/split/#did-the-clocks-stay-within-the-plan)
on a second SSH connection to the same driver. It checks the same harness
commit. Only the original connection forwards HTTP. The observer adds
traffic and CPU cost. Keep `ssh.time` and `driver.stderr` for the workload,
`witness-ssh.time` and `witness.stderr` for the second connection, and
`observer_cpu_ns` for the local sampling process. These exclude remote
sshd CPU. Elapsed time includes the workload.

From the reviewed checkout, use the extracted result directory and
the exact run SHA. The audit binds the timing stream to the responder
exit, workload transport, plan and recovery observations.

```sh
python3 -B -m bench.soak.origin.split.witness --require-clocks --audit "$results" "$reviewed_sha"
```

Check both `covered` and `clock_gaps`. New diagnostics require coverage
and an empty list of gaps. A guest without readable Hyper-V time or a
reported synchronization state leaves this diagnostic inconclusive.
Keep the [clock observations](../../bench/soak/origin/split/#what-did-each-host-report)
with the result. To inspect an older archive, omit `--require-clocks`.
Its missing records appear as `["not recorded"]`.

Retain `witness.jsonl`, `witness-exit.json` and `timing.json` even on
failure. A missing receipt or insufficient clock coverage leaves the
run unqualified. Compare the original workload and application scores
separately. If the pair completes and scores agree, a workload miss
remains a miss even when the audit cannot establish coverage. A clean
workload with incomplete timing exits 2. A stalled or failed timing
responder can interrupt the diagnostic or invalidate the transport
even after traffic ends. In that case keep the original scores alongside
exit 2. Never derive drift or reading inputs from this check.
