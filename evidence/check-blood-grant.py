"""Requires the checked original GrantBridge.olean and extracted C# modules on LEAN_PATH."""
import os,sys,subprocess,shutil,tempfile,re
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from verification.blood_grant import read, extract
from verification.blood_count import extract as read_count, project, saved_count

def check(tmp):
    src=tmp/'src'
    src.mkdir()
    for p in (root/'src/blood').glob('[!.]*.blood'):
        shutil.copy(p,src)
    gate=src/'gate.blood'
    original=gate.read_text()
    env=dict(os.environ,LEAN_PATH=str(tmp)+os.pathsep+os.environ['LEAN_PATH'])
    def lean(*args):
        return subprocess.run(['lean',*args],cwd=tmp,env=env,text=True,capture_output=True)
    def build(case,old=None,new=None):
        if old and original.count(old)!=1: raise ValueError(old)
        gate.write_text(original.replace(old,new) if old else original)
        folder=tmp/case
        subprocess.run(['blood','build','--emit','ir','-o',str(folder)],cwd=src,check=True)
        extract(folder,tmp/'BloodGrantBytes.lean')
        result=lean('-o','BloodGrantBytes.olean','BloodGrantBytes.lean')
        if result.returncode: raise ValueError(result.stdout+result.stderr)
        return folder
    def verify(changed=False):
        options=[] if changed else ['--root='+str(root/'lean'),'-o','BloodGrant.olean']
        result=lean(*options,str(root/'lean/BloodGrant.lean'))
        if changed:
            if result.returncode!=1 or not any("'BloodGrant.decision'" in l and 'sorryAx' in l for l in result.stdout.splitlines()):
                raise ValueError(result.stdout[:1500]+result.stderr)
        else:
            if result.returncode or 'sorryAx' in result.stdout:
                raise ValueError(result.stdout[:1500]+result.stderr)
            print(result.stdout,end='')
    folder=build('original')
    verify()
    early=lean(str(root/'lean/ExpectPool.lean'))
    if early.returncode or 'sorryAx' in early.stdout or "'ExpectPool.across'" not in early.stdout:
        raise ValueError(early.stdout+early.stderr)
    print(early.stdout,end='')
    phases=root/'lean/GrantPhases.lean'
    def check_count(folder,reset):
        read_count(folder,tmp/'CountBytes.lean')
        result=lean('-o','CountBytes.olean','CountBytes.lean')
        if result.returncode: raise ValueError(result.stdout+result.stderr)
        options=[] if reset else ['--root='+str(root/'lean'),'-o','GrantPhases.olean']
        result=lean(*options,str(phases))
        if reset:
            if result.returncode!=1 or not any("'GrantPhases.both'" in line and 'sorryAx' in line
                                                for line in result.stdout.splitlines()):
                raise ValueError(result.stdout[:1500]+result.stderr)
            print('Lean rejected restarting the count after a grant.')
        else:
            if result.returncode or 'sorryAx' in result.stdout:
                raise ValueError(result.stdout+result.stderr)
            print(result.stdout,end='')
    check_count(folder,False)
    path=project(folder)
    for args in ('i64 %r_223, i64 %r_224', 'i64 %r_102, i64 %r_103', 'i64 %r_502, i64 %r_503'):
        if path.count(args)!=1: raise ValueError('Missing operand pair '+args)
        swapped=', '.join(reversed(args.split(', ')))
        try: saved_count(path.replace(args,swapped))
        except ValueError as err:
            if str(err)!='Unexpected upload count operand path': raise
            print('Reader rejected swapped operands',args)
        else: raise ValueError('Accepted swapped operands '+args)
    result=lean('--root='+str(root/'lean'),'-o','UploadHistory.olean',str(root/'lean/UploadHistory.lean'))
    if result.returncode or 'sorryAx' in result.stdout: raise ValueError(result.stdout+result.stderr)
    print(result.stdout,end='')
    subprocess.run([sys.executable,'-u',str(root/'tla/check-upload-race.py'),'--lean'],
                   cwd=tmp,env=env,check=True)
    caller=src/'upload.blood'
    code=caller.read_text()
    if code.count('mut tails, start, until')!=1: raise ValueError('missing count argument')
    caller.write_text(code.replace('mut tails, start, until','mut tails, 0, until'))
    changed=build('reset')
    verify()
    check_count(changed,True)
    caller.write_text(code)
    modules={p:p.read_text() for p in folder.glob('*.ll')}
    for label,old,new,reason in [
        ('different quota callee',r'call fastcc i64 @blood\$wire_wire\.upload_limit\$[0-9a-f]{32}\(\)',
         'call fastcc i64 @other_quota()','Unrecognized body gate'),
        ('changed index',r'%r_33 = add nuw i64 %r_31, %r_32',
         '%r_33 = add nuw i64 %r_31, %r_31','Unrecognized body gate')]:
        edits={p:re.sub(old,new,s) for p,s in modules.items()}
        if edits==modules: raise ValueError('Missing control '+label)
        try: read(edits)
        except ValueError as err:
            if str(err)!=reason: raise
            print('Reader rejected',label)
        else: raise ValueError(label)
    for label,old,new,sent,status,seen,wrong,right in [
        ('quota','{ 16 }','{ 17 }','false',100,16,1,2),
        ('switch','status >= 102','status >= 101','false',101,0,0,2),
        ('repeat','2, 0, 0, 2]','2, 1, 0, 2]','true',100,1,1,0)]:
        build(label,old,new)
        verify(True)
        model=(root/'lean/BloodGrant.lean').read_text().split('theorem decision')[0]
        args=f'{sent} {status} {seen}'
        (tmp/'Witness.lean').write_text(model+f'''
theorem witness : step {args} = some {wrong} ∧
    BudgetGateIL.execute {args} = some {right} ∧
    grantSpec {args} {right} ∧ ¬ grantSpec {args} {wrong} := by
  exact ⟨rfl,rfl,by simp [grantSpec],by simp [grantSpec]⟩
#print axioms witness
end BloodGrant
''')
        result=lean('Witness.lean')
        if result.returncode or 'sorryAx' in result.stdout: raise ValueError(result.stdout+result.stderr)
        print(result.stdout,end='')
        print('Lean rejected',label,'and checked',args,'Blood',wrong,'C# and Rattle',right)

if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=root.parent/'scratch') as tmp: check(Path(tmp))
