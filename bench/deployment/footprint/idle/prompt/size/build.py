"""Compare .NET 11 Native AOT defaults and --Os with identical managed inputs."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from ....first_fill.checked.native.build import STORE, compiler_input, verify

PIN = "f6bc52f296b26f72d5aed3e9e9e2e5a3407ba695"
ROOT = Path(__file__).resolve().parents[3]


def build(out):
    archive = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       "src/csharp", STORE])
    controls = {}
    for arm in ("direct", "shipping"):
        target = out / arm
        (target / "jit").mkdir(parents=True)
        with TemporaryDirectory() as tmp:
            tree = Path(tmp).resolve()
            subprocess.run(["tar", "-x"], input=archive, cwd=tree, check=True)
            for name in ("Store", "Probe"):
                if name == "Probe":
                    for patch, *flags in (("counters.patch",), ("conserve/config.patch", "--unidiff-zero")):
                        subprocess.run(["git", "apply", *flags, ROOT / patch], cwd=tree, check=True)
                output = tree / name
                size = arm == "shipping"
                subprocess.run(["dotnet", "publish", tree / STORE, "-c", "Release", "--disable-build-servers",
                                "-r", "linux-x64", "--self-contained", "-p:PublishAot=true",
                                "-p:InvariantGlobalization=true", "-p:CppCompilerAndLinker=g++",
                                "-p:ServerGarbageCollection=true", f"-p:PathMap={tree}=/_/wirelab",
                                f"-p:SourceRevisionId={PIN}", "-o", output,
                                *(["-p:OptimizationPreference=Size"] if size else [])], check=True)
                library = compiler_input(tree)
                obj = tree / STORE / "obj/Release/net11.0/linux-x64"
                rsp = (obj / "native/Store.ilc.rsp").read_text(encoding="utf-8-sig")
                opts = rsp.replace(str(tree), "/_/wirelab").splitlines()
                if opts.count("--Os") != int(size) or "--Ot" in opts:
                    raise ValueError("unexpected code generation")
                if size:
                    opts.remove("--Os")
                inputs = opts, library.read_bytes(), (obj / "Store.dll").read_bytes()
                if not size:
                    controls[name] = inputs
                elif inputs != controls[name]:
                    raise ValueError(f"{name} managed inputs or compiler options changed")
                if name == "Store":
                    shutil.copy2(library, target / "jit")
                elif library.read_bytes() != (target / "jit/Http11.dll").read_bytes():
                    raise ValueError("probe changed the HTTP library")
                print(arm, name, verify(output / "Store", False))
                shutil.copy2(output / "Store", target / name)
    (out / "copy").mkdir()
    (out / "copy/Store").hardlink_to(out / "direct/Store")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
