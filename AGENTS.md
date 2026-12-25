Read [CONTRIBUTING.md](CONTRIBUTING.md) before changing anything. Skip issues labelled `claimed` unless the `Expires` time in the holder's latest comment has passed. Label yours `claimed` before you start and comment with your branch name and a new `Expires`.

## Comparing production servers

Use the [source and test index](comparison/README.md#production-server-sources) and the pinned submodules under `comparison/sources/`. A normal clone leaves them empty. From the repository root, run `git submodule update --init --depth 1 -- comparison/sources/nginx` for one upstream, or `bash evidence/clone-sources.sh` for sparse checkouts of all nine. Run `python evidence/check-citations.py` after fetching all nine.

Treat the upstream trees as read-only comparison material. Keep project code, build outputs and tests outside those trees. Use the recorded revisions and avoid `--remote`. When a source informs a change, cite the upstream code and test at that commit, record the decision it affected and distinguish source review from running the upstream test. See [CONTRIBUTING.md](CONTRIBUTING.md#how-can-i-compare-a-production-server) for updating pins.
