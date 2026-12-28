"""Exercise one artificial readiness notification in an otherwise real listener."""
from pathlib import Path
import re
import resource
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory

from ...first_fill.check import PROGRESS, build
from ...first_fill.writer.reconnect.frames.capture import digest
from .edit import PIN

HERE = Path(__file__).parent
MODEL = 'vigil/models/idle_retry.vigil'
MARK = re.compile(r'  ([a-z]+)\(([0-9]+)\) ([0-9]+)')


def observe(app, schedule):
    text = subprocess.check_output(['dotnet', app, schedule], text=True, timeout=15)
    lines = text.splitlines()
    previous = -1
    for label, line in zip(('parked', 'report', 'pending', 'outcome'), lines, strict=True):
        mark = MARK.fullmatch(line)
        if not mark or mark[1] != label or int(mark[3]) <= previous:
            raise ValueError('missing or reordered marks')
        previous = int(mark[3])
    return lines


def capture(root, tree, destination):
    archive = subprocess.check_output(['git', 'archive', PIN, 'global.json', 'Directory.Build.props', PROGRESS])
    subprocess.run(['tar', '-xC', tree], input=archive, check=True)
    project = tree / PROGRESS
    csproj = project / 'Progress.csproj'
    source = csproj.read_text()
    reference = '<ProjectReference Include="$(Library)" />'
    if source.count(reference) != 1:
        raise ValueError('review Progress')
    csproj.write_text(source.replace(reference, '<Reference Include="Http11" HintPath="Http11.dll" />'))
    copyfile(HERE / 'Report.cs', project / 'Program.cs')
    copyfile(root / 'stock/jit/Http11.dll', project / 'Http11.dll')
    host = tree / 'host'
    build(project, host)
    output = ['-- Linux .NET 11. Injected readiness on loopback. Monotonic ns per process.']
    pins = {}
    for arm, label in (('stock', 'stock'), ('scratch', 'retry')):
        library = host / 'Http11.dll'
        key = arm + '/jit/Http11.dll'
        copyfile(root / key, library)
        pins[key] = digest(library)
        output.append(f'-- {label} Http11.dll sha256 {pins[key]}')
        for i, schedule in enumerate(('reuse', 'eof', 'stop'), 1):
            expect = 'violates empty_wait' if arm == 'stock' else 'holds'
            output += ['', f'trace "{label}, {schedule}"', f'  from scenario {i} seed 0', f'  expect {expect}']
            output.extend(observe(host / 'Progress.dll', schedule))
        output.append('')
        if digest(library) != pins[key]:
            raise ValueError('library changed')
    if len(set(pins.values())) != 2:
        raise ValueError('identical libraries')
    recorded = tree / 'marks.trace'
    recorded.write_text('\n'.join(output))
    subprocess.run(['vigil/bin/vigil', 'judge', MODEL, recorded, '--unit', 'ns'], check=True)
    with destination.open('x') as stream:
        stream.write(recorded.read_text())


if __name__ == '__main__':
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with TemporaryDirectory() as tmp:
        capture(Path(sys.argv[1]).resolve(), Path(tmp), Path(sys.argv[2]))
