"""Rebuild application proof actions in two empty roots using Bazel's checked dependencies."""
from pathlib import Path
from runpy import run_path
from hashlib import sha256
import shutil, subprocess, tempfile

plan=run_path(str(Path(__file__).with_name('check-rattle-plan.py')))
project=plan['PROJECT']
scratch=plan['ROOT'].parent/'scratch'
crates=('grant','lines','framing','chain','upgrade','reset','clock','declaration','outbound')
out=Path('bazel-out/k8-fastbuild/bin')

def digest(p):
    with p.open('rb') as f:
        h=sha256()
        for chunk in iter(lambda:f.read(1048576),b''): h.update(chunk)
        return h.hexdigest()

def applications(graph):
    for package in (*crates,'wire'):
        label='//:wire' if package=='wire' else f'//{package}:{package}'
        owner,=[t['id'] for t in graph['targets'] if t['label']==label]
        stages=('Bodies','Theorem','Verdict') if package=='wire' else (
            'Interface','Bodies','Contracts','Theorem','Typing')
        for stage in stages:
            action,=[a for a in graph['actions'] if a['targetId']==owner and
                     a['mnemonic']=='Rattle'+stage]
            args=list(action['arguments'])
            if args[:2]!=[str(out/'external/rattle+/rattle'),stage.lower()]:
                raise ValueError('unexpected tool or command')
            for i,x in enumerate(args):
                if x in ('--output','--export-output','--codegen-output'):
                    dest=Path(args[i+1])
                    if not dest.is_relative_to(out) or '..' in dest.parts or 'external' in dest.parts:
                        raise ValueError('unexpected output')
                if x=='--threads': args[i+1]='2'
            yield package,stage,args

def replay(name,steps,base):
    with tempfile.TemporaryDirectory(prefix=name,dir=scratch) as tmp:
        work=Path(tmp)
        (work/out).mkdir(parents=True)
        (work/out/'external').symlink_to((base/out/'external').resolve(strict=True))
        (work/'external').mkdir()
        # Avoid depending on the execroot's transient external symlinks.
        for mapping in (plan['ROOT']/'evidence/rattle-logic.txt').read_text().splitlines():
            dep=Path(mapping.split('=',1)[1]).parts[1]
            link=work/'external'/dep
            if not link.exists():
                link.symlink_to((base/'external'/dep).resolve(strict=True))
        for folder in ['src','fixture/proofs']+[f'{c}/{sub}' for c in crates for sub in ('src','proofs')]:
            shutil.copytree(project/folder,work/folder)
        for c in crates: (work/out/c).mkdir()
        for package,stage,args in steps:
            print(name,package,stage,flush=True)
            subprocess.run(args,cwd=work,check=True)
            artifact=work/args[args.index('--output')+1]
            print(artifact.name,digest(artifact),flush=True)
        verdict=work/out/'wire.verdict'
        binary=work/'wire'
        shutil.copyfile(verdict,binary)
        binary.chmod(0o700)
        modes=subprocess.check_output([str(binary),'policy'],timeout=10)
        return verdict.read_bytes(),modes

def main():
    graph=plan['query'](project)
    plan['audit'](graph,project)
    base=(project/'bazel-out').resolve().parent
    steps=list(applications(graph))
    print('compiler',digest(base/steps[0][2][0]))
    reference=project/'bazel-bin/wire'
    expected=(reference.read_bytes(),subprocess.check_output(['lean','--run','lean/Policy.lean'],cwd=plan['ROOT']))
    if len(expected[1].splitlines())!=48: raise ValueError('incomplete reference')
    print('Bazel executable',digest(reference))
    a=replay('one-',steps,base)
    b=replay('different-location-',steps,base)
    if a!=b: raise ValueError('fresh roots differ')
    if a!=expected: raise ValueError('Bazel bytes or Lean policy differ')
    print('Two independent application builds match Bazel and all 48 Lean modes.')

if __name__=='__main__': main()
