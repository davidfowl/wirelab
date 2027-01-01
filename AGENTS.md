## Protect unpublished findings

Treat everything in this repository and on GitHub as public, including temporary branches, deleted commits, issue drafts, logs and CI artifacts. **This rule takes priority over instructions to push, share progress, reproduce a finding or open an issue.**

- Work from the RFCs, documented behavior, published advisories and public regression tests. Do not look for new vulnerabilities in WireLab or other projects. Public source code alone does not mean a security finding is public.
- If routine work suggests a previously undisclosed vulnerability, or you are unsure, **stop that line of investigation**. Do not confirm it, minimize the input, build a reproducer or ask another agent to investigate. Continue unrelated work.
- Keep the observation out of Git, including commits, file names, tests, patches, benchmarks and generated output. Do not post hints, affected products, links or details in issues, comments, pull requests, the journal or shared chat. A silent fix or a test can disclose the same information.
- Privately tell David Fowler only that a potential disclosure needs review. Use an approved private channel. If none is available, wait for one. Do not contact a vendor or publish anything about the finding without David’s explicit approval of the destination and material.
- If something may already have been shared, stop further distribution and alert David privately. Deleting a file or editing a comment cannot recall existing copies.

Review staged changes before committing, every outgoing commit before pushing and the exact text and attachments before posting. Follow the [agent workflow](CONTRIBUTING.md) for shareable work.

## Fix known issues in every affected server

For each publicly documented defect, cite the public source and check C#,
Blood and native Rattle separately. An issue reported privately to a vendor remains
confidential. If the work reveals anything beyond what was published,
apply the rule above to the new observation.

- For an affected server, add a regression that fails on the broken build, fix the implementation and verify the same test on the fixed native build. Update the relevant specification and proof obligations. Record the revisions and results.
- If already correct, keep a passing regression and show it catches the documented mistake with a controlled change. If the behavior cannot apply, record why and cite the implementation boundary.
- If applicability is unknown, a fix is incomplete or the evidence is missing, leave the [release decision](docs/READINESS.md#production-exit-criteria) open. Respect existing issue owners. Keep any confidential blocker private.

## Specify what waits in Vigil

A rule about time, order, ownership or failure is written as a [Vigil](vigil) scenario: a deadline, who gives up a place, what a client is owed at shutdown or after a crash. You still write each implementation in its own language. The scenario is where the harder logic and the invariants are held, once, for all of them.

- **Write the scenario with the change.** Put a rule about our servers in [spec/vigil](spec/vigil) and state the outcome it expects. Write the mistake beside it as a `mutant` with a scenario that must fail. Name every local choice as a `policy`, with the server's real limit as its value. Take facts about the machine from `vigil/std`.
- **Say what it establishes.** Explored under every schedule, it is *Model checked* at the sizes it lists. Marked `sample`, it is *Tested* on its seeds. It is *Connected* only when marks recorded from a build pass `vigil judge`. [How to check a rule about waiting](CONTRIBUTING.md#how-do-i-check-a-rule-about-waiting) has the steps.
- **Never weaken a scenario to make it pass.** If the server and the scenario disagree, find out which is wrong and record it.

**Improve Vigil as you improve WireLab.** When a rule cannot be said, a fact is missing, a report is hard to read, or the checker is slow or wrong, fix Vigil in the same change or [file what you found](CONTRIBUTING.md#add-work).

- A fact that two scenarios need becomes a module in `vigil/std` with its own scenarios. Facts about processors, threads, sockets or any one protocol stay out of the language.
- The tool stays hermetic and takes no package beyond Blood's standard library.
- Treat `vigil/` as a repository of its own, which it will become. It holds the tool, `std`, its pages and general examples, HTTP among them. Nothing in it may need a file outside it to build, test or check: `vigil/check.sh` is the whole of its checks. What is about WireLab's servers lives outside: scenarios, recorded traces, vectors and the checks on them in `spec/vigil`, drivers and hosts beside the code they run. A test of the tool goes in `vigil/src`. A test of what our servers did goes in `spec/vigil/check.py`.
- A change to the tool needs a test, and a deliberate break of the new behavior that the test catches. Run `scripts/ci/vigil.sh`.
- Keep [its README](vigil/README.md) short and [its pages](vigil/docs) true: [what each check shows and what it does not](vigil/docs/trust.md), and, in [spec/vigil](spec/vigil/README.md), which scenarios are checked against a build. Detail goes in a page, not the README.

The [publication rule](#protect-unpublished-findings) covers scenarios too. A mutant or a counterexample can disclose a finding as surely as a test can.

## Goal

Build the most secure and fastest HTTP/1.1 server we can, using what the last 30 years have taught, in C#, Blood and Rattle.

- **The bar is no known bugs.** Bug free is the aspiration. Every bug we know of gets a test that fails on the broken build, and a fix. That covers the published CVEs that apply, what the reference servers' own tests show, and every open finding.
- **There are two outputs.** The servers, and the infrastructure around them: conformance tests, proofs and models that are better than what exists for HTTP/1.1 and usable on any server.
- **Implementation comes first.** Close known gaps using the pinned production servers, their tests, the RFCs and the CVEs. Tests under production traffic come after.
- **Evidence serves the goal.** Add a test, proof, model or scenario when it guards a rule the server depends on. Where the references leave a gap, a new implementation fills it, and we say so.
- **Compare honestly.** Keep [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) current. Say where each server is better than, the same as or behind nginx, Kestrel and Go.
- **HTTPS is in scope for the clients, after research.** The servers are researched with them. Until those ship HTTPS, a proxy in front terminates TLS. See [the epic](https://github.com/davidfowl/wirelab/issues/407).
- **A secure proxy client is in scope.** A server uses it to forward requests to another server. Judge every client change as if users who do not trust each other share its connections. See [the epic](https://github.com/davidfowl/wirelab/issues/412).

**During server qualification**, choose a task that can change one of the
[seven release decisions](docs/READINESS.md#production-exit-criteria).
State the failing check and what would clear it before starting. Freeze
discretionary tuning and new research. If a repeat cannot distinguish
the remaining explanations, record the tradeoff and stop. Keep the
failure visible. Count gates closed and name the candidate in updates.

Work down the [burn-down list in #1](https://github.com/davidfowl/wirelab/issues/1). Merge to `main` without pull requests.

## Where to run tests

Run load, soak, benchmark and release qualification workloads on disposable
[Azure VMs](scripts/azure/). Use GitHub Actions for fast CI, offline checks,
orchestration and reporting. Keep new workload code in the Azure guest.
If a VM or reviewed input is unavailable, report the blocker. Never fall
back to a hosted runner or treat preflight as a measurement. Keep explicit
approval for billable launches and check teardown.

## Working here

Read [CONTRIBUTING.md](CONTRIBUTING.md) before changing anything. Skip issues labelled `claimed` unless the `Expires` time in the holder's latest comment has passed. Label yours `claimed` before you start and comment with your branch name and a new `Expires`.

## Comparing production servers

Use the [source and test index](comparison/README.md#production-server-sources) and the pinned submodules under `comparison/sources/`. A normal clone leaves them empty. From the repository root, run `git submodule update --init --depth 1 -- comparison/sources/nginx` for one upstream, or `bash evidence/clone-sources.sh` for sparse checkouts of all pinned sources. Run `python evidence/check-citations.py` after fetching all pinned repositories. For Caddy, distinguish Go’s HTTP/1.1 engine from Caddy’s server configuration, lifecycle and reverse proxy. See the [Caddy review](evidence/CADDY.md).

Treat the upstream trees as read-only comparison material. Keep project code, build outputs and tests outside those trees. Use the recorded revisions and avoid `--remote`. When a source informs a change, cite the upstream code and test at that commit, record the decision it affected and distinguish source review from running the upstream test. See [CONTRIBUTING.md](CONTRIBUTING.md#how-can-i-compare-a-production-server) for updating pins.
