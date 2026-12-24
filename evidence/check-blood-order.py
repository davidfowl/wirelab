"""Vary build history in otherwise fresh source roots, one factor per trial."""
from pathlib import Path
import hashlib,shutil,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
sources=sorted((root/'direct/blood').glob('[!.]*.blood'))
with tempfile.TemporaryDirectory(dir=root.parent/'scratch') as tmp:
    for name in ('plain','checked','late-file','check','lint'):
        work=Path(tmp)/name
        work.mkdir()
        order=sources if name!='late-file' else sorted(sources,key=lambda f:f.name=='request_once.blood')
        for f in order: shutil.copyfile(f,work/f.name)
        if name!='plain':
            for action in ((name,) if name in ('check','lint') else ('check','lint')): subprocess.run(['blood',action],cwd=work,check=True)
        subprocess.run(['blood','build','-o','wire'],cwd=work,check=True)
        data=(work/'wire').read_bytes()
        print(name,len(data),hashlib.sha256(data).hexdigest(),flush=True)
