"""Run inside the direct proof build with freshly generated BloodBytes."""
from pathlib import Path
import hashlib,os,subprocess,sys,tempfile
project=Path(__file__).resolve().parents[1]

def check():
    lean=project/'lean/BloodIR.lean'
    dirs=[Path(x) for x in os.environ['LEAN_PATH'].split(os.pathsep)]
    def module(name):
        return next(p/(name+'.lean') for p in dirs if (p/(name+'.lean')).is_file())
    for path in [lean,project/'verification/blood_ir.py',project/'verification/grant_contract.py',
                 *[project/f'verification/ir/{x}.template' for x in ('select','coding_step','line_step')],
                 *[module(x) for x in ('BloodBytes','CodingBytes','Observed','LineBytes','FrameSpec','ChainSpec','LineSpec')]]:
        print(path.name,hashlib.sha256(path.read_bytes()).hexdigest(),flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        env=dict(os.environ,LEAN_PATH=tmp+os.pathsep+os.environ['LEAN_PATH'])
        def compile(path,ok=True):
            p=subprocess.run(['lean','--root='+str(path.parent),'-o',str(work/(path.stem+'.olean')),str(path)],
                cwd=tmp,env=env,capture_output=True,text=True)
            if ok:
                if p.returncode or 'sorryAx' in p.stdout: raise RuntimeError(p.stdout+p.stderr)
                print(p.stdout.strip(),flush=True)
            return p
        for mod in ['BloodIR','Sections','SectionWire','FieldWire','JointSection']:
            path=lean.with_name(mod+'.lean')
            if path!=lean: print(path.name,hashlib.sha256(path.read_bytes()).hexdigest(),flush=True)
            compile(path)
        fields=lean.with_name('FieldWire.lean').read_text()
        if fields.count('if tchar c then')!=1: raise ValueError('field guard changed')
        loose=fields.replace('if tchar c then','if tchar c ∨ c = 32 then')
        path=work/'LooseName.lean'
        path.write_text(loose)
        p=compile(path,False)
        if p.returncode!=1 or not any("FieldWire.exact'" in line and 'sorryAx' in line for line in p.stdout.splitlines()):
            raise RuntimeError(p.stdout+p.stderr)
        path.write_text(loose.split('theorem separateIff')[0]+"""
theorem extraSpace : separate [88,32,58,65] = some ([88,32],[65]) := by rfl
#print axioms extraSpace
end FieldWire
""")
        compile(path)
        print('Lean rejected SP before the colon and checked the changed split of X :A.',flush=True)
        original=lean.with_name('SectionWire.lean').read_text()
        if original.count('if budget < 2')!=1: raise ValueError('budget guard changed')
        changed=original.replace('if budget < 2','if budget < 1')
        path=work/'MissingCharge.lean'
        path.write_text(changed)
        p=compile(path,False)
        if p.returncode!=1 or not any("SectionWire.exact'" in line and 'sorryAx' in line for line in p.stdout.splitlines()):
            raise RuntimeError(p.stdout+p.stderr)
        path.write_text(changed.split('theorem scanIff')[0]+"""
theorem undercharged : scan decision 1 [13,10,65] = some ([],[65]) := by rfl
#print axioms undercharged
end SectionWire
""")
        compile(path)
        print('Lean rejected a one-byte budget for the two-byte final CRLF and checked the remaining byte.',flush=True)
    subprocess.run([sys.executable,str(project/'evidence/check-line-split.py')],check=True)

if __name__=='__main__': check()
