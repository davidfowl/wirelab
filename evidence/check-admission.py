"""A local negative control for the code between the three proven lookups and I/O."""
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import os
import re
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.interop import server

PROJECT = ROOT / "src/csharp"
DLL = Path("bin/Release/net11.0/Direct.dll")
REQUEST = (b"POST /echo HTTP/1.1\r\nHost: local.test\r\n"
           b"Transfer-Encoding: custom, chunked\r\nExpect: 100-continue\r\n\r\n")

def first_status(binary, expected):
    with server(["dotnet", str(binary), "serve"], 18094):
        with socket.create_connection(("127.0.0.1",18094),timeout=5) as s, s.makefile("rb") as r:
            s.sendall(REQUEST)
            line = r.readline()
            if not line.startswith(f"HTTP/1.1 {expected} ".encode()):
                raise AssertionError((expected,line))
            print(line.decode().strip())

def snapshot(binary):
    return [subprocess.check_output(["dotnet",str(binary),name]) for name in ("cil","coding-cil","capability-cil")]

def rejected_by_lean(binary, proof, expected, work):
    src = proof/"CallerIL.lean"
    shutil.copy(src,work)
    env=dict(os.environ,LEAN_PATH=os.pathsep.join((str(work),str(proof))))
    subprocess.run(["python",str(ROOT/"verification/caller.py"),str(binary),str(work/"CallerBytes.lean")],check=True)
    subprocess.run(["lean","-o","CallerBytes.olean","CallerBytes.lean"],cwd=work,env=env,check=True)
    verdict=subprocess.run(["lean","CallerIL.lean"],cwd=work,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    source=src.read_text()
    at=source.index("theorem "+expected+" ")
    low=source[:at].count("\n")+1
    high=source[:source.index("\n\n",at)].count("\n")+1
    failures=re.findall(r"CallerIL.lean:(\d+):\d+: error:",verdict.stdout)
    if (verdict.returncode!=1 or not failures or not low<=int(failures[0])<=high
        or not re.search(r"CallerIL.safeInvitation.*sorryAx",verdict.stdout)):
        raise RuntimeError(verdict.stdout[:1600])
    print("Lean rejected the caller at",expected)

if __name__=="__main__":
    proof=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None
    first_status(PROJECT/DLL,501)
    check = "if (error != 0) throw new Rejection(error);"
    lookup = "int error = Capability.Lookup((int)mode, chain.Unsupported ? 1 : 0);"
    source=(PROJECT/"Server.cs").read_text()
    if source.count(check)!=1 or source.count(lookup)!=1:
        raise RuntimeError("Expected one capability check")
    mutations = {
        "arguments": source.replace("chain.Unsupported ? 1 : 0","chain.Unsupported ? 0 : 1"),
        "savedResult": source.replace(check,""),
        "cut": source.replace(lookup,"if (chain.Unsupported) goto Passed; "+lookup)
                     .replace(check,check+" Passed:"),
    }
    for theorem,changed in mutations.items():
        with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as folder:
            tmp = Path(folder)
            for src in [ROOT/"global.json", *PROJECT.glob("*.cs"), PROJECT/"Direct.csproj"]:
                shutil.copy(src,tmp)
            (tmp/"Server.cs").write_text(changed)
            subprocess.run(["dotnet","build","-c","Release"],cwd=tmp,check=True)
            if snapshot(PROJECT/DLL)!=snapshot(tmp/DLL):
                raise AssertionError("Mutation changed the extracted lookup evidence")
            first_status(tmp/DLL,100)
            print("Identical lookup snapshots. The changed caller invited an unsupported upload.")
            if proof: rejected_by_lean(tmp/DLL,proof,theorem,tmp)
