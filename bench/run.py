"""Run at the project root after verification. Keep services isolated."""
import os, subprocess, sys, tempfile
sys.path.insert(0,os.getcwd())
from tests.interop import DLL,RATTLE,server
from tests.direct_checks import CS, BLOOD

os.environ["Logging__LogLevel__Default"]="Warning"
targets=[("CSharp-direct",CS,18094),("Blood-direct",BLOOD,18095)]
if "--direct" not in sys.argv:
    targets.extend([("Kestrel11-adapter",["dotnet",DLL],18090),("Blood-package",["comparison/blood-http/wire"],18091)])
rounds = 2 if "--smoke" in sys.argv else 50
trials = 1 if "--smoke" in sys.argv else 5
with tempfile.TemporaryDirectory() as tmp:
    load=tmp+"/load"
    subprocess.run(["go","build","-o",load,"bench/load.go"],check=True)
    if RATTLE=="src/rattle/compat":
        exe=tmp+"/compat"
        subprocess.run(["rustc","--edition=2024","-O","-A","dead_code","src/rattle/src/main.rs","-o",exe],check=True)
        targets.append(("rustc-compat",[exe],18092))
    else:
        targets.append(("Rattle-candidate",[RATTLE],18092))
    print("server,trial,route,lanes,requests,seconds,rps,p50_us,p95_us,p99_us",flush=True)
    for trial in range(trials):
        for name,cmd,port in targets:
            with server(cmd,port):
                for route in ("health","echo"):
                    for lanes in (1,4):
                        def measure(n):
                            return subprocess.check_output([load,str(port),str(lanes),str(n),route],timeout=120,text=True).strip()
                        measure(min(10,rounds))
                        print(name,trial+1,route,lanes,measure(rounds),sep=",",flush=True)
        targets.append(targets.pop(0))
