"""Export the Release Wire.Chunk CIL and optionally check the public library against it."""
import argparse
import json
from pathlib import Path
import subprocess

if __package__:
    from .dispatch_path import INSPECT
else:
    from dispatch_path import INSPECT


SYMBOLS = ('isEmpty', 'byteAt', 'hexDigit', 'invalid', 'tryParse', 'rejection',
           'classifyByte', 'advance', 'length')


def inspect(assembly):
    data = json.loads(subprocess.check_output(['dotnet', INSPECT, 'chunk', assembly]))
    raw = bytes.fromhex(data['bytes'])
    code = bytearray(raw)
    tokens = {}
    # Inspect resolves each member by reflection. Keep the names in the
    # instruction rows so even two calls trading places fail comparison.
    for row in data['rows']:
        key = row['symbol']
        if key is None:
            continue
        start, end = row['start'], row['end']
        opcode = 'newobj' if key in ('invalid', 'rejection') else 'call'
        if key not in SYMBOLS or row['name'] != opcode or end != start + 5:
            raise ValueError(f'Unexpected Chunk instruction: {row}')
        token = raw[start + 1:end]
        if tokens.setdefault(key, token) != token:
            raise ValueError(f'Inconsistent token for {key}')
        code[start + 1:end] = bytes(4)
    if tokens.keys() != set(SYMBOLS):
        raise ValueError(f'Missing Chunk members: {set(SYMBOLS) - tokens.keys()}')
    data['bytes'] = bytes(code)

    # Each Step starts with ldsfld of its own verified Cells field. Preserve
    # the opcode, every following instruction, and all observed cell values.
    for table in ('classes', 'transitions'):
        step = bytes.fromhex(data[table]['code'])
        data[table]['code'] = step[:1] + bytes(4) + step[5:]
    return raw, tokens, data


def extract(assembly, path, library=None):
    raw, tokens, direct = inspect(assembly)
    if library is not None:
        _, _, public = inspect(library)
        for key in direct:
            if direct[key] != public[key]:
                raise ValueError(f'Direct and public Wire.Chunk differ in {key}')
        print(f'Direct and public Wire.Chunk match ({len(raw)} bytes), including both Step methods and tables')

    with Path(path).open('w') as out:
        print('namespace ChunkBytes', file=out)
        print('def code : List Nat :=', list(raw), file=out)
        for key in SYMBOLS:
            print('def', key, ': List Nat :=', list(tokens[key]), file=out)
        print('end ChunkBytes', file=out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('assembly', type=Path)
    parser.add_argument('path', type=Path)
    parser.add_argument('--library', type=Path)
    args = parser.parse_args()
    extract(args.assembly, args.path, args.library)
