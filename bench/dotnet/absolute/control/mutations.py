"""Challenge the public request oracle on separately rebuilt libraries."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from capture import prepare, prior


def challenge(work):
    stock, variant = prepare(work)
    for app in (stock, variant):
        prior.invoke(app, "check")
    target = work / "src/csharp/Target.cs"
    source = target.read_text()
    for before, after, first in (
        ("suffix.IndexOf('?')", "suffix.LastIndexOf('?')", "http://a??"),
        ("raw.Substring(end,length)", "raw.Substring(0,length)", "http://a/?"),
        ('length==0?"/"', 'length==0?""', "http://a"),
    ):
        target.write_text(prior.change(source, before, after))
        built = prior.build(target.parent / "Http11")
        for ext in ("dll", "pdb"):
            shutil.copy(built / f"Http11.{ext}", variant)
        result = subprocess.run(["dotnet", prior.DRIVER, "check"], cwd=variant, timeout=60,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if not result.returncode or not any(line.endswith("Incomplete request pair for " + first)
                                           for line in result.stdout.splitlines()):
            raise ValueError(f"unexpected outcome for {after}: {result.stdout[:500]}")
        print(f"caught {after} on {first}", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        challenge(Path(directory))
