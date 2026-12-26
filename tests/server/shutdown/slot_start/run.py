"""Build separate console probes against temporary Http11 project references."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from tests.server.admission.probe import ROOT, instrument
from . import variant

HERE = Path(__file__).parent
ARMS = ("stock", "inline", "async")
PROJECT = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net11.0</TargetFramework>
    <OutputType>{output}</OutputType>
    <ImplicitUsings>enable</ImplicitUsings>
    <Nullable>enable</Nullable>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
    <NuGetAudit>false</NuGetAudit>
  </PropertyGroup>
  {reference}
</Project>"""


def project(root, name, reference=""):
    folder = root / name
    folder.mkdir()
    templates = HERE / "front" if name in ("Front", "Wave", "Listener", "Fanout") else HERE
    if name == "Groups":
        templates = HERE / "front/groups"
    shutil.copy(templates / (name + ".cs.in"), folder / (name + ".cs"))
    file = folder / (name + ".csproj")
    file.write_text(PROJECT.format(output="Exe" if reference else "Library", reference=reference))
    return file


def build(root, name, arm):
    root.mkdir()
    shutil.copy(ROOT / "global.json", root)
    src = root / "src/csharp"
    # The project currently lists shared library sources explicitly.
    # Leave the CLI, routes and standalone fixture out of the build tree.
    libdir = ROOT / "src/csharp/Http11"
    manifest = libdir / "Http11.csproj"
    (src / "Http11").mkdir(parents=True)
    shutil.copy(manifest, src / "Http11")
    for group in ET.parse(manifest).iter("Compile"):
        for relative in group.attrib["Include"].split(";"):
            file = Path(relative)
            if file.parent != Path("..") or file.suffix != ".cs" or file.name.startswith("Fixture"):
                raise ValueError("unexpected library source")
            shutil.copy(libdir / file, src)
    measure_front = name in ("Front", "Listener")
    injected = name != "Cost" and not measure_front
    candidate = arm.partition("-")[0]
    gate = "async" if candidate in ("split", "lift", "wave", "signal", "pool", "groups", "first") else candidate
    variant.apply(src / "Server.cs", gate, injected)
    if name == "Join":
        # Hold one slot after a failed launch. Replay TLC's skip control
        # by removing the whole wait, leaving the gate itself unchanged.
        name = "Live"
        changes = [(variant.WAIT, variant.WAIT.replace("return;", "{ await Hooks.BeforeExit(index); return; }"))]
        join = "for (int i = 0; i < launched; i++) await slots[i];"
        if arm.endswith("-skip"):
            changes.append((join, ""))
        elif arm == "inline-skip-one":
            changes.append((join, "if (launched != 1) " + join))
        instrument(src / "Server.cs", changes)
    if name == "Start":
        # Failure probe only. The token remains live until the snapshot.
        marker = "var idle = new IdleSlots("
        instrument(src / "Server.cs", [(marker, "accepting = Hooks.Cleanup; " + marker)])
    if candidate != gate or measure_front:
        from .front.variants import configure
        configure(src, candidate, measure_front)
    if name == "Wave":
        from .front.variants import observe_stop
        observe_stop(src, arm)
    if injected:
        project(root, "Hooks")
        instrument(src / "Http11/Http11.csproj", [
            ("</Project>", '<ItemGroup><ProjectReference Include="../../../Hooks/Hooks.csproj" /></ItemGroup></Project>')
        ])
    app = project(root, name, '<ItemGroup><ProjectReference Include="../src/csharp/Http11/Http11.csproj" /></ItemGroup>')
    if name == "Groups":
        from .front.groups.check import observe
        observe(src, app)
    if name == "Fanout":
        from .front.variants import observe_signal
        observe_signal(src, candidate)
        shutil.copy(ROOT / "tests/library/csharp/ScheduleContext.cs", app.parent)
    if name == "Listener" and arm.endswith(("-phases", "-register", "-scale")):
        from .front.variants import phases
        phases(src, app.with_suffix(".cs"))
        if arm.endswith(("-register", "-scale")):
            from .front.registration import counters
            counters(src, app.with_suffix(".cs"))
            if arm.endswith("-scale"):
                shutil.copy(HERE / "front/Scale.cs.in", app.with_suffix(".cs"))
    result = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q", app],
                            cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
    if result.returncode:
        raise RuntimeError(result.stdout)
    binary = app.parent / "bin/Release/net11.0" / (name + ".dll")
    lib = binary.with_name("Http11.dll").read_bytes()
    if any(t in lib for t in (b"FixtureApplication", b"FixtureOptions", b"Cost.dll", b"Live.dll")):
        raise ValueError("unexpected application in library")
    if binary.with_name("Hooks.dll").exists() != injected:
        raise ValueError("unexpected observer dependency")
    return binary


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("probe", choices=["Live", "Cost", "Start", "Join", "Observe"])
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        arms = ARMS[1:] if args.probe in ("Live", "Join") else ARMS
        if args.probe == "Join":
            arms = (*arms, "inline-skip", "async-skip", "inline-skip-one")
        probe = "Cost" if args.probe == "Observe" else args.probe
        apps = {a: build(Path(tmp) / a, probe, a) for a in arms}
        observers = ("shared", "dedicated") if args.probe == "Observe" else (None,)
        order = [(a, o) for o in observers for a in arms]
        if probe == "Cost":
            order += order[::-1]
        for index, (arm, observer) in enumerate(order):
            args_for_app = [arm, "Join"] if args.probe == "Join" else [arm]
            if observer:
                args_for_app.append(observer)
            result = subprocess.run(["dotnet", apps[arm], *args_for_app], text=True,
                                    stdout=subprocess.PIPE, timeout=180)
            if result.returncode:
                print(result.stdout)
                result.check_returncode()
            for line in result.stdout.splitlines():
                if probe == "Cost":
                    print(json.dumps(dict(run=index, arm=arm, **json.loads(line))), flush=True)
                else:
                    print(arm, line, flush=True)


if __name__ == "__main__":
    main()
