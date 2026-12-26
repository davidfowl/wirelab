"""Check the idle slot rule and three altered versions that close two connections for one client."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib,os,shutil,subprocess,tempfile
root=Path(__file__).resolve().parent
jar=Path(os.getenv('TLC_JAR',root.parents[1]/'scratch/tla2tools.jar'))
if hashlib.sha256(jar.read_bytes()).hexdigest()!='936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88':
    raise RuntimeError('unexpected TLC jar')
def check(fault):
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(root/'IdleSlots.tla',tmp)
        Path(tmp,'IdleSlots.cfg').write_text((root/'IdleSlots.cfg').read_text().replace('"none"',f'"{fault}"'))
        p=subprocess.run(['java',f'-Djava.io.tmpdir={tmp}','-Xmx1g','-XX:+UseParallelGC','-cp',str(jar),'tlc2.TLC','-workers','1','IdleSlots'],
                         cwd=tmp,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=300)
    expect='No error has been found' if fault=='none' else 'Invariant OnePerClient is violated'
    if expect not in p.stdout or (p.returncode==0)!=(fault=='none'): raise ValueError(fault+'\n'+p.stdout[-2000:])
    states=[line for line in p.stdout.splitlines() if 'distinct states found' in line][-1]
    return f'{fault}: {expect}. {states}'
with ThreadPoolExecutor(2) as pool:
    for line in pool.map(check,['none','freeLast','forgetClosing','noRecheck']): print(line,flush=True)
