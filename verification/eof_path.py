"""Resolve the Release Session filters, the WriteError call and its await."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from verification import body as reader

INSPECT = reader.INSPECT
WRITE = 'Wire::System.Threading.Tasks.ValueTask WriteError(Int32)'
PUMP = 'Wire::System.Threading.Tasks.Task`1[Http11.HttpField[]] Pump(Mode, Int32, BodyBuffer, System.IO.Stream)'
COMMITTED = 'System.Boolean committed'
EOF = 'System.IO.EndOfStreamException'
INVALID = 'System.IO.InvalidDataException'
STATUS = 'Wire+Rejection::Int32 get_Status()'
WRAP = INVALID + '::Void .ctor(System.String, System.Exception)'


def extract(dll: Path, output: Path):
    body = reader.Body(dll, inspect=INSPECT)
    rows, at = body.rows, body.by_pc
    inner, outer = sorted(body.data['filters'], key=lambda c: c['FilterOffset'])
    i, j = inner['FilterOffset'], inner['HandlerOffset']
    k, handler = outer['FilterOffset'], outer['HandlerOffset']
    end = j + inner['HandlerLength']
    pump, writer = body.only(PUMP), body.only(WRITE)
    # Without its await the compiler pops the task and the failure is lost.
    try:
        body.match(writer, f'call {WRITE}\nawait {reader.VALUE_TASK}')
    except ValueError as error:
        raise ValueError('unexpected WriteError await') from error
    body.match(pump, f'call {PUMP}\nawait {reader.TASK}`1[Http11.HttpField[]]')
    write, leave = rows[writer]['start'], rows[writer + 2]
    if not (outer['TryOffset'] < inner['TryOffset'] <= rows[pump]['start'] and rows[pump + 1]['end'] < i < j < end <= k < handler < write
            and i == inner['TryOffset'] + inner['TryLength'] and k == outer['TryOffset'] + outer['TryLength']
            and leave['name'] == 'leave.s' and rows[at[leave['targets'][0]]]['name'] == 'ret'):
        raise ValueError('unexpected exception regions')

    # Two edges enter this region from outside its straight line. The filter
    # and handler are roots, and a normal exit from the try joins the selector test.
    test = handler + outer['HandlerLength']
    external = [(r['start'], t) for r in rows if not k <= r['start'] <= write for t in r['targets'] if k <= t <= write]
    if (external != [(k - 2, test)] or rows[at[k - 2]]['name'] != 'leave.s'
            or {p for p in body.roots if k <= p <= write} != {k, handler}):
        raise ValueError('unexpected entry into error selection')

    # The selector is unnamed. It starts each exchange at zero, and only the
    # handler sets it.
    selector = rows[at[test]]['slot']
    stores = body.writes(selector)
    if len(stores) != 2 or rows[stores[0]]['end'] >= rows[pump]['start'] or not handler < rows[stores[1]]['start'] < test:
        raise ValueError('unexpected selector store')
    body.match(stores[0] - 1, f'ldc 0\nstloc {selector}')

    # Bind the typed stores. Lean checks the opcodes and corresponding reloads.
    def store(pc, expected):
        row = rows[at[pc]]
        if row['name'] != 'stloc.s' or not row['slot'].startswith(expected + ' '):
            raise ValueError('unexpected store for ' + expected)
        return body.slot(row['slot'])

    def token(pc, symbol):
        return body.token(at[pc], symbol)

    def sole(symbol, lo, hi):
        [value] = {tuple(body.token(n, symbol)) for n, r in enumerate(rows) if lo <= r['start'] < hi and r['symbol'] == symbol}
        return list(value)

    skip = rows[at[test] + 3]
    clear = rows[at[skip['end']] + 1]
    values = dict(
        eofLocal=store(i + 12, EOF), exceptionLocal=store(k + 12, 'System.Exception'),
        savedLocal=store(k + 21, 'System.Exception'), selectorLocal=body.slot(selector),
        rejectionLocal=store(rows[writer - 7]['start'], 'Wire+Rejection'),
        committed=body.slot(COMMITTED), skipWrite=clear['targets'][0] - clear['end'],
        skipHandler=skip['targets'][0] - skip['end'],
        inner=list(body.raw[i:end]), outer=list(body.raw[k:write + 5]),
        eof=token(i, EOF), text=sole('Incomplete request body', j, end), ctor=sole(WRAP, j, end),
        exception=token(k, 'System.Exception'), invalid=sole(INVALID, k, handler), reject=sole('Wire+Rejection', k, write),
        status=sole(STATUS, handler, write), write=token(write, WRITE))
    # Both skipped paths leave the exchange. A committed reply returns, and
    # an exchange without an error continues at the quota test.
    if clear['targets'] != [leave['start']] or not leave['end'] < skip['targets'][0] < leave['targets'][0]:
        raise ValueError('unexpected exit from error selection')
    reader.write(output, 'EOFBytes', values)


if __name__ == "__main__":
    extract(Path(sys.argv[1]), Path(sys.argv[2]))
