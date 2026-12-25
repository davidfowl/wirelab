"""Check uninstrumented Release IL, including the losing compare-exchange branch.

The decoder links a particular instruction sequence to Retry.lean by review.
It does not verify the JIT, CLR atomicity, caller preconditions or scheduling.
"""
import hashlib
from pathlib import Path
import subprocess
import tempfile

from tests.server.admission.budget_retry.run import HERE, stage


def main():
    project = HERE / "il"
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=project, check=True, timeout=180)
    inspector = project / "bin/Release/net11.0/Inspect.dll"
    for variant in ("retry", "refuse"):
        with tempfile.TemporaryDirectory() as tmp:
            library = stage(Path(tmp), variant, controlled=False) / "Http11.dll"
            result = subprocess.run(["dotnet", inspector, library], capture_output=True,
                                    text=True, timeout=30)
            print(variant, hashlib.sha256(library.read_bytes()).hexdigest(), result.stdout.strip())
            if variant == "retry":
                result.check_returncode()
            elif result.returncode != 1 or not result.stdout.startswith("TryReserve mismatch IL_"):
                raise ValueError("expected rejection of immediate refusal: " + result.stderr)


if __name__ == "__main__":
    main()
