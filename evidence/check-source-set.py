"""List native suite code and proof inputs for before/after comparisons."""
import hashlib
from pathlib import Path
root=Path(__file__).resolve().parents[1]
extensions={'.go','.py','.sh','.cs','.csproj','.lean','.rs','.rt','.antt','.blood',
            '.tla','.cfg','.dfy','.bazel','.template','.lock','.toml'}
skip={'obj','bin','.blood','__pycache__','.git','.lake','bench'}
def paths(folder):
    for p in folder.iterdir():
        if p.name in skip or p.is_symlink() or p == root/'comparison/sources': continue
        if p.is_dir():
            yield from paths(p)
        elif (p.suffix in extensions or p.name in {'global.json','.bazelversion','rattle-logic.txt','antt-project.json'}) and p!=root/'dafny/Http.cs':
            yield p
for path in sorted(paths(root)):
    print(hashlib.sha256(path.read_bytes()).hexdigest(),path.relative_to(root))
