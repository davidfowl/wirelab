"""Run after the Lean bridges. Keep changed builds in a separate temporary directory."""
from pathlib import Path
import hashlib,os,shutil,subprocess,sys,tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from verification.blood_ir import extract

def change(path,old,new):
    text=path.read_text()
    if text.count(old)!=1: raise ValueError(old)
    path.write_text(text.replace(old,new))

def check(work):
    src=work/'blood'
    src.mkdir()
    for path in (ROOT/'src/blood').glob('[!.]*.blood'): shutil.copy(path,src)
    env=dict(os.environ,LEAN_PATH=str(work)+os.pathsep+os.environ['LEAN_PATH'])
    def compile_ir(name):
        out=work/name
        subprocess.run(['blood','build','--emit','ir','-o',str(out)],check=True,cwd=src)
        extract(out,work/'BloodBytes.lean')
        subprocess.run(['lean','-o','BloodBytes.olean','BloodBytes.lean'],cwd=work,env=env,check=True)
        return out
    def verify():
        return subprocess.run(['lean',str(ROOT/'lean/BloodIR.lean')],cwd=work,env=env,capture_output=True,text=True)
    out=compile_ir('original')
    subprocess.run([sys.executable,str(ROOT/'evidence/check-ir-linkage.py'),str(out)],check=True)
    subprocess.run([sys.executable,str(ROOT/"evidence/check-combined.py")],cwd=work,env=env,check=True)
    # Link the same shards that were inspected, in the fresh output directory.
    subprocess.run(['sh','bootstrap.sh'],cwd=out,check=True,env=dict(os.environ,JOBS='2'))
    exe=out/'blood0'
    modes=subprocess.check_output([str(exe),'policy'],timeout=10)
    if modes!=subprocess.check_output(['lean','--run',str(ROOT/'lean/Policy.lean')]) or len(modes.splitlines())!=48:
        raise ValueError('Linked program disagrees with Lean')
    print('All 48 modes from linked IR match Lean',hashlib.sha256(exe.read_bytes()).hexdigest())
    change(src/'policy.blood','.Empty, .Fixed, .Reject,','.Empty, .Eof, .Reject,')
    change(src/'coding_table.blood','1, 2, 3, 4, 3, 4','1, 2, 3, 2, 3, 4')
    change(src/'line_table.blood','octet == 10','octet == 11')
    compile_ir('wrong_cells')
    p=verify()
    for theorem in ('framing','satisfies','raw'):
        if p.returncode!=1 or not any("BloodIR."+theorem+"'" in s and 'sorryAx' in s for s in p.stdout.splitlines()):
            raise ValueError(p.stdout[:2000]+p.stderr[:200])
    print('Lean rejected altered fixed framing, duplicate chunked and post-CR decisions')
    change(src/'coding_table.blood','state * 2 + column','state + column')
    try: compile_ir('wrong_stride')
    except ValueError as e:
        if str(e)!='Unrecognized LLVM layout for coding_step': raise
        print('The LLVM reader rejected the changed indexing instructions')
    else: raise ValueError('Changed stride accepted')

with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp: check(Path(tmp))
