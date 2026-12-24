# Code generation and extraction

Run these commands from the repository root after [setting up the toolchains](../docs/guide.md#toolchains).

- `python tools/generate.py` evaluates Lean decision tables and updates the generated source files. The other `generate_*.py` modules implement individual tables.
- `./scripts/verify-cil.sh` builds the comparison assembly and uses [cil.py](cil.py) to extract instructions for Lean. It also checks deliberately changed assemblies.
- [verification/prove.sh](../verification/prove.sh) checks the standalone implementation and runs its own controls.
