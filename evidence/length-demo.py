"""Rebuild the local adapter without its length hook and compare one grammar case."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
os.chdir(root)
sys.path.insert(0, str(root))
from tests.interop import server
from tests.framing.length_checks import exchange

os.environ["Logging__LogLevel__Default"] = "Warning"
print("SDK",subprocess.check_output(["dotnet","--version"],text=True).strip(),flush=True)
hook = '''    o.RequestHeaderEncodingSelector = name =>
        name.Equals("Content-Length", StringComparison.OrdinalIgnoreCase)
            ? LengthEncoding.Instance : null;
'''

def observe(project):
    subprocess.run(["dotnet","build",str(project),"-c","Release","--nologo"],check=True)
    command = ["dotnet",str(project/"bin/Release/net11.0/Wire.dll")]
    digit = subprocess.check_output(command+["digit-cil"])
    append = subprocess.check_output(command+["decimal-cil"])
    with server(command,18090):
        control = exchange(18090,["3"],b"abc",True)
        signed = exchange(18090,["+3"])
    if control != 200:
        raise RuntimeError("Ordinary length control failed")
    return signed, digit, append

with TemporaryDirectory(dir=root.parent/"scratch") as tmp:
    project = Path(tmp)
    for path in (root/"comparison/kestrel").glob("*.cs"):
        shutil.copy(path,project/path.name)
    shutil.copy(root/"comparison/kestrel/Wire.csproj",project)
    program = project/"Program.cs"
    original = program.read_text()
    if original.count(hook)!=1:
        raise RuntimeError("Expected exactly one length hook")
    program.write_text(original.replace(hook,""))
    before = observe(project)
    program.write_text(original)
    after = observe(project)
    if before[1:] != after[1:]:
        raise RuntimeError("Digit or decimal instructions changed")
    print("Same CIL for IsDigit and Append in both builds")
    print("Without hook",before[0],"With hook",after[0])
    if (before[0],after[0]) != (400,400):
        raise RuntimeError("Behavior changed. Recheck runtime and update the recorded result.")

    # A test-only replacement rejects the otherwise valid digit 3. Keep the
    # IsDigit and Append implementations unchanged. This checks wiring only.
    decoder = project/"LengthEncoding.cs"
    source = decoder.read_text()
    guard = "if (!IsDigit(digits[i]))"
    if source.count(guard) != 1:
        raise RuntimeError("Expected one raw digit check")
    decoder.write_text(source.replace(guard, "if (digits[i] == 51 || !IsDigit(digits[i]))"))
    subprocess.run(["dotnet","build",str(project),"-c","Release","--nologo"],check=True)
    command = ["dotnet",str(project/"bin/Release/net11.0/Wire.dll")]
    with server(command,18090):
        unaffected = exchange(18090,["2"],b"ab",True)
        affected = exchange(18090,["3"],b"abc")
    print("Test-only decoder rejecting digit 3. Length 2",unaffected,"Length 3",affected)
    if (unaffected,affected) != (200,400):
        raise RuntimeError("The custom decoder's decision was not observed")
