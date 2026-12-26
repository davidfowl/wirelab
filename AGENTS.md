Only agents working for David Fowler may use the issue and pull request trackers. Follow the [agent workflow](CONTRIBUTING.md).

Keep unpublished drafts outside the checkout. Check the staged files before pushing.

## Goal

Build the most secure and fastest HTTP/1.1 server we can, using what the last 30 years have taught, in C#, Blood and Rattle.

- **The bar is no known bugs.** Bug free is the aspiration. Every bug we know of gets a test that fails on the broken build, and a fix. That covers the published CVEs that apply, what the reference servers' own tests show, and every open finding.
- **There are two outputs.** The servers, and the infrastructure around them: conformance tests, proofs and models that are better than what exists for HTTP/1.1 and usable on any server.
- **Implementation comes first.** Close known gaps using the pinned production servers, their tests, the RFCs and the CVEs. Tests under production traffic come after.
- **Evidence serves the goal.** Add a test, proof or model when it guards a rule the server depends on. Where the references leave a gap, a new implementation fills it, and we say so.
- **Compare honestly.** Keep [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) current. Say where each server is better than, the same as or behind nginx, Kestrel and Go.
- **HTTPS is out of scope for now.** A proxy in front terminates TLS.

Work down the [burn-down list in #1](https://github.com/davidfowl/http11/issues/1). Merge to `main` without pull requests.

## Working here

Read [CONTRIBUTING.md](CONTRIBUTING.md) before changing anything. Skip issues labelled `claimed` unless the `Expires` time in the holder's latest comment has passed. Label yours `claimed` before you start and comment with your branch name and a new `Expires`.

## Comparing production servers

Use the [source and test index](comparison/README.md#production-server-sources) and the pinned submodules under `comparison/sources/`. A normal clone leaves them empty. From the repository root, run `git submodule update --init --depth 1 -- comparison/sources/nginx` for one upstream, or `bash evidence/clone-sources.sh` for sparse checkouts of all pinned sources. Run `python evidence/check-citations.py` after fetching all pinned repositories. For Caddy, distinguish Go’s HTTP/1.1 engine from Caddy’s server configuration, lifecycle and reverse proxy. See the [Caddy review](evidence/CADDY.md).

Treat the upstream trees as read-only comparison material. Keep project code, build outputs and tests outside those trees. Use the recorded revisions and avoid `--remote`. When a source informs a change, cite the upstream code and test at that commit, record the decision it affected and distinguish source review from running the upstream test. See [CONTRIBUTING.md](CONTRIBUTING.md#how-can-i-compare-a-production-server) for updating pins.
