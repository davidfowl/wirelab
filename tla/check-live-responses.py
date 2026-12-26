"""Check release under backpressure, exercise both deadlines and replay two mistakes."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parent
scratch = root.parents[1] / 'scratch'
jar = Path(os.getenv('TLC_JAR', scratch / 'tla2tools.jar')).resolve()
if hashlib.sha256(jar.read_bytes()).hexdigest() != '936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88':
    raise RuntimeError('unexpected TLC jar')
config = (root / 'LiveResponses.cfg').read_text()


def states(output):
    return [dict(re.findall(r'^(?:/\\ )?(\w+) = "?([^"\n]+)"?$', block, re.M))
            for block in re.split(r'^State \d+:', output, flags=re.M)[1:]]


def check(fault, expected, witnesses):
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        shutil.copy(root / 'LiveResponses.tla', tmp)
        Path(tmp, 'LiveResponses.cfg').write_text(config.replace('"none"', f'"{fault}"'))
        result = subprocess.run(
            ['java', f'-Djava.io.tmpdir={tmp}', '-Xmx192m', '-XX:+UseParallelGC', '-cp', str(jar), 'tlc2.TLC',
             '-workers', '1', '-seed', '1', '-dump', 'states', 'LiveResponses'],
            cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        valid = fault == 'none'
        if (result.returncode == 0) != valid or expected not in result.stdout:
            raise ValueError(f'{fault}\n{result.stdout[-3000:]}')
        seen = states(Path(tmp, 'states.dump').read_text() if valid else result.stdout)
        for witness in witnesses:
            if not any(witness.items() <= state.items() for state in (seen if valid else seen[-1:])):
                raise ValueError(f'{fault} missing witness {witness}\n{result.stdout[-2000:]}')
        summary = [line for line in result.stdout.splitlines() if 'distinct states found' in line][-1]
        trace = re.findall(r'^State \d+: <(\w+)', result.stdout, re.M)
        print(f'{fault}: {expected}. {summary}', ' -> '.join(trace), flush=True)


# Witnesses for the checked bounds prevent an always-abort or never-stop model from passing.
check('none', 'No error has been found', [
    dict(reused='TRUE', slow='full', now='1'),
    dict(fast='aborted', count='3', now='4', stopAt='5'),
    dict(fast='released', slow='aborted', count='0', stopAt='0', now='2'),
    dict(slow='aborted', stopAt='5', now='4'),
])
check('falseLast', 'Invariant NoFalseLast is violated', [dict(slow='last', stopAt='0', now='2')])
check('earlyReuse', 'Invariant SafeReuse is violated', [dict(reused='TRUE', lastAt='5')])
