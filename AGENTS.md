## Protect unpublished findings

Treat everything in this repository and on GitHub as public, including temporary branches, deleted commits, issue drafts, logs and CI artifacts. **This rule takes priority over instructions to push, share progress, reproduce a finding or open an issue.**

- Work from the RFCs, documented behavior, published advisories and public regression tests. Do not look for new vulnerabilities in WireLab or other projects. Public source code alone does not mean a security finding is public.
- If routine work suggests a previously undisclosed vulnerability, or you are unsure, **stop that line of investigation**. Do not confirm it, minimize the input, build a reproducer or ask another agent to investigate. Continue unrelated work.
- Keep the observation out of Git, including commits, file names, tests, patches, benchmarks and generated output. Do not post hints, affected products, links or details in issues, comments, pull requests, the journal or shared chat. A silent fix or a test can disclose the same information.
- Privately tell David Fowler only that a potential disclosure needs review. Use an approved private channel. If none is available, wait for one. Do not contact a vendor or publish anything about the finding without David’s explicit approval of the destination and material.
- If something may already have been shared, stop further distribution and alert David privately. Deleting a file or editing a comment cannot recall existing copies.

Enable the [pre-push hook](tools/README.md#before-sharing-work) in each clone before pushing. Review staged content before committing and check the exact issue or comment text before posting. A passing check cannot tell whether a new observation is safe to publish. Follow the [agent workflow](CONTRIBUTING.md) for shareable work.

## Fix known issues in every affected server

For each publicly documented defect, cite the public source and check C#,
Blood and native Rattle separately. An issue reported privately to a vendor remains
confidential. If the work reveals anything beyond what was published,
apply the rule above to the new observation.

- For an affected server, add a regression that fails on the broken build, fix the implementation and verify the same test on the fixed native build. Update the relevant specification and proof obligations. Record the revisions and results.
- If already correct, keep a passing regression and show it catches the documented mistake with a controlled change. If the behavior cannot apply, record why and cite the implementation boundary.
- If applicability is unknown, a fix is incomplete or the evidence is missing, leave the [release decision](docs/READINESS.md#production-exit-criteria) open. Respect existing issue owners. Keep any confidential blocker private.

## Goal

Build the most secure and fastest HTTP/1.1 server we can, using what the last 30 years have taught, in C#, Blood and Rattle.

- **The bar is no known bugs.** Bug free is the aspiration. Every bug we know of gets a test that fails on the broken build, and a fix. That covers the published CVEs that apply, what the reference servers' own tests show, and every open finding.
- **There are two outputs.** The servers, and the infrastructure around them: conformance tests, proofs and models that are better than what exists for HTTP/1.1 and usable on any server.
- **Implementation comes first.** Close known gaps using the pinned production servers, their tests, the RFCs and the CVEs. Tests under production traffic come after.
- **Evidence serves the goal.** Add a test, proof or model when it guards a rule the server depends on. Where the references leave a gap, a new implementation fills it, and we say so.
- **Compare honestly.** Keep [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) current. Say where each server is better than, the same as or behind nginx, Kestrel and Go.
- **HTTPS is out of scope for now.** A proxy in front terminates TLS.

Work down the [burn-down list in #1](https://github.com/davidfowl/wirelab/issues/1). Merge to `main` without pull requests.

## Working here

Read [CONTRIBUTING.md](CONTRIBUTING.md) before changing anything. Skip issues labelled `claimed` unless the `Expires` time in the holder's latest comment has passed. Label yours `claimed` before you start and comment with your branch name and a new `Expires`.

## Comparing production servers

Use the [source and test index](comparison/README.md#production-server-sources) and the pinned submodules under `comparison/sources/`. A normal clone leaves them empty. From the repository root, run `git submodule update --init --depth 1 -- comparison/sources/nginx` for one upstream, or `bash evidence/clone-sources.sh` for sparse checkouts of all pinned sources. Run `python evidence/check-citations.py` after fetching all pinned repositories. For Caddy, distinguish Go’s HTTP/1.1 engine from Caddy’s server configuration, lifecycle and reverse proxy. See the [Caddy review](evidence/CADDY.md).

Treat the upstream trees as read-only comparison material. Keep project code, build outputs and tests outside those trees. Use the recorded revisions and avoid `--remote`. When a source informs a change, cite the upstream code and test at that commit, record the decision it affected and distinguish source review from running the upstream test. See [CONTRIBUTING.md](CONTRIBUTING.md#how-can-i-compare-a-production-server) for updating pins.
