"""Generate the two-column origin decision tables from Lean."""
from pathlib import Path
import json
import os
import subprocess


def table(env, model, name, stem, row, column, rows, outcomes, description):
    subprocess.run(['lean', '-o', model+'.olean', model+'.lean'], cwd='lean', env=env, check=True)
    cells = json.loads(subprocess.check_output(
        ['lean', 'Emit'+('Conditions' if name=='Condition' else name)+'.lean'], cwd='lean', env=env, text=True))
    size = 2 * rows
    if len(cells) != size or set(cells) != outcomes:
        raise ValueError(f'bad {name} matrix')
    banner = f'// Generated from lean/{model}.lean. {description}\n'
    values = ', '.join(map(str, cells))
    Path(f'direct/csharp/{name}Table.g.cs').write_text(banner+f'''static class {name}Table {{
    private static readonly int[] Cells = {{ {values} }};
    public static int Step(int {row},int {column}) => Cells[{row} * 2 + {column}];
}}
''')
    Path(f'direct/blood/{stem}_table.blood').write_text(banner+f'''namespace wire

priv fn {stem}_step({row}: u64, {column}: bool) -> u16 {{
    let cells: [u16; {size}] = [{values}]
    cells[{row}*2 + (if {column} {{ 1 }} else {{ 0 }})]
}}
''')
    Path(f'rattle/src/{stem}_table.rs').write_text(banner+f'''pub fn step({row}: usize, {column}: bool) -> usize {{
    const CELLS: [usize; {size}] = [{values}];
    CELLS[{row} * 2 + {column} as usize]
}}
''')


def generate():
    env = dict(os.environ, LEAN_PATH=str(Path('lean').resolve()))
    table(env, 'Conditions', 'Condition', 'condition', 'predicates', 'write', 4,
          {0,304,412}, 'Bits: failed If-Match, excluded, write.')
    table(env, 'DateGate', 'DateGate', 'date_gate', 'tag', 'date', 3,
          {0,1}, 'Rows: absent, passes, fails. Columns: date inactive, active.')
    table(env, 'ByteRanges', 'RangeGate', 'range_gate', 'plan', 'enabled', 3,
          {200,206,416}, 'Rows: ignore, unsatisfied, partial. Columns: disabled, enabled.')


if __name__ == '__main__':
    generate()
