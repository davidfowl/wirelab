"""Check compiled partial-response publication and reproduce each control on loopback."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from verification.delivery import extract
from tests.client.range_client_checks import fixture, origin, partial_reply

CS=ROOT/'src/csharp'
DLL=Path('bin/Release/net11.0/Direct.dll')
CONTROLS=[
    ('length','b-a+1==size','b-a+2==size',1,3,1,1),
    ('branch','if (!Fits(','if (Fits(',3,4,1,3),
    ('offsets','Emit(output,stage,206,a,b,token)','Emit(output,stage,206,b,a,token)',2,3,2,1),
]

def exercise(dll,last,total,interval):
    wire=partial_reply(last,total)
    with origin() as listener:
        fixture(listener,['dotnet',str(dll)],wire,None if interval is None else f'206 2 {interval}\nxy'.encode())

def main():
    with TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
        work=Path(tmp)
        env=dict(os.environ,LEAN_PATH=str(work))
        def lean(name,ok=True):
            result=subprocess.run(['lean','-o',name+'.olean',name+'.lean'],cwd=work,
                                  env=env,text=True,capture_output=True)
            output=result.stdout+result.stderr
            if ok:
                assert result.returncode==0 and 'sorryAx' not in output,output
                if name=='DeliveryIL': print(output.strip())
            else:
                assert result.returncode!=0 and 'DeliveryIL.decoded' in output and 'sorryAx' in output,output
        for m in ('ByteRanges','ReturnedRange','DeliveryIL'):
            shutil.copy(ROOT/'lean'/(m+'.lean'),work)
        lean('ByteRanges')
        lean('ReturnedRange')
        source=work/'RangeClient.cs'
        for f in [ROOT/'global.json',CS/'Direct.csproj',*CS.glob('*.cs')]:
            shutil.copy(f,work)
        original=source.read_text()
        baseline=extract(CS/DLL,work/'DeliveryBytes.lean')
        lean('DeliveryBytes')
        lean('DeliveryIL')
        for name,before,after,last,total,left,right in CONTROLS:
            exercise(CS/DLL,last,total,'1-2' if last==2 else None)
            assert original.count(before)==1
            source.write_text(original.replace(before,after))
            subprocess.run(['dotnet','build','-c','Release'],cwd=work,check=True)
            altered=extract(work/DLL,work/'DeliveryBytes.lean')
            assert (baseline['check']==altered['check'])==(name!='length')
            assert (baseline['caller']==altered['caller'])==(name=='length')
            lean('DeliveryBytes')
            lean('DeliveryIL',False)
            # Require a positive kernel-checked counterexample, independently of
            # any tactic failures in the original proof on the changed build.
            prefix=(work/'DeliveryIL.lean').read_text().split('theorem decoded :')[0]
            (work/'Counter.lean').write_text(prefix+f"""
theorem witness : run ⟨1,9,1,{last},2,some {total},false⟩ = some (.emit 206 {left} {right}) := by decide
theorem violates :
    ¬ (ByteRanges.delivery 1 9 1 {last} 2 (some {total}) ∧ {left} = 1 ∧ {right} = {last}) := by
  unfold ByteRanges.delivery
  omega
#print axioms witness
#print axioms violates
end DeliveryIL
""")
            lean('Counter')
            exercise(work/DLL,last,total,f'{left}-{right}')
            print(f'{name}: Lean rejected the change and proved the observed emission 206 2 {left}-{right} for 1-{last}/{total}')

if __name__=='__main__':
    main()
