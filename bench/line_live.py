"""Compare two Blood builds, alternating order and checking every response."""
import hashlib,statistics,subprocess,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from tests.interop import server

def main(table,branch):
    bins={'table':Path(table).resolve(),'range':Path(branch).resolve()}
    for name,binary in bins.items():
        print(name,hashlib.sha256(binary.read_bytes()).hexdigest(),file=sys.stderr)
    with tempfile.TemporaryDirectory() as d:
        load=d+'/load'
        subprocess.run(['go','build','-o',load,'bench/load.go'],check=True)
        print('variant,trial,route,lanes,requests,seconds,rps,p50_us,p95_us,p99_us',flush=True)
        rates={}
        for trial in range(8):
            for key in (list(bins) if trial%2==0 else list(reversed(bins))):
                with server([str(bins[key]),'serve'],18095):
                    for route in ['health','headers','echo']:
                        def run(n):
                            return subprocess.check_output([load,'18095','1',str(n),route],text=True,timeout=40).strip()
                        run(2)
                        result=run(20)
                        print(key,trial+1,route,1,result,sep=',',flush=True)
                        rates.setdefault((key,route),[]).append(float(result.split(',')[2]))
        for route in ['health','headers','echo']:
            pairs=[r/t for r,t in zip(rates['range',route],rates['table',route],strict=True)]
            print(route,'paired median ratio',round(statistics.median(pairs),3),'range',round(min(pairs),3),round(max(pairs),3),'wins',sum(r>1 for r in pairs),file=sys.stderr)
if __name__=='__main__': main(*sys.argv[1:])
