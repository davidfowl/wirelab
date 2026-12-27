"""Resolve the Release Session or ProcessRequest filters, the WriteError call and its await."""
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
    _extract(reader.Body(dll, inspect=INSPECT), output)


def extract_split(dll: Path, output: Path):
    """Opt in to the experimental method and its nullable return convention."""
    _extract(reader.Body(dll, 'ProcessRequest', inspect=INSPECT), output)


def _extract(body, output):
    split = body.name == 'ProcessRequest'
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
            and (split or leave['name'] == 'leave.s' and rows[at[leave['targets'][0]]]['name'] == 'ret')):
        raise ValueError('unexpected exception regions')

    # Session joins the selector test on a normal exit. ProcessRequest
    # returns directly on success, so only the exception roots enter here.
    test = handler + outer['HandlerLength']
    external = [(r['start'], t) for r in rows if not k <= r['start'] <= write for t in r['targets'] if k <= t <= write]
    if (external != ([] if split else [(k - 2, test)])
            or (not split and rows[at[k - 2]]['name'] != 'leave.s')
            or {p for p in body.roots if k <= p <= write} != {k, handler}):
        raise ValueError('unexpected entry into error selection')

    # The selector is unnamed. It starts each exchange at zero, and only the
    # handler sets it.
    selector = _typed(rows[at[test]], 'System.Int32') if split else rows[at[test]]['slot']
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
    committed = _typed(rows[1], 'System.Boolean') if split else COMMITTED
    values = dict(
        eofLocal=store(i + 12, EOF), exceptionLocal=store(k + 12, 'System.Exception'),
        savedLocal=store(k + 21, 'System.Exception'), selectorLocal=body.slot(selector),
        rejectionLocal=store(rows[writer - 7]['start'], 'Wire+Rejection'),
        committed=body.slot(committed), skipWrite=clear['targets'][0] - clear['end'],
        skipHandler=skip['targets'][0] - skip['end'],
        inner=list(body.raw[i:end]), outer=list(body.raw[k:write + 5]),
        eof=token(i, EOF), text=sole('Incomplete request body', j, end), ctor=sole(WRAP, j, end),
        exception=token(k, 'System.Exception'), invalid=sole(INVALID, k, handler), reject=sole('Wire+Rejection', k, write),
        status=sole(STATUS, handler, write), write=token(write, WRITE))
    # Both paths through the committed test join immediately after the await.
    if clear['targets'] != [leave['start']]:
        raise ValueError('unexpected exit from error selection')
    if split:
        cleanup = _split_cleanup(body, committed, inner, outer)
        _split_returns(body, writer, skip, cleanup)
    elif not leave['end'] < skip['targets'][0] < leave['targets'][0]:
        raise ValueError('unexpected exit from error selection')
    reader.write(output, 'EOFBytes', values)


def _typed(row, expected):
    slot = row['slot']
    if not (slot or '').startswith(expected + ' '):
        raise ValueError(f'expected {expected} local at {row["start"]}')
    return slot


def _split_cleanup(body, committed, inner, outer):
    """Check the exception unwind through the three finally blocks."""
    rows, at = body.rows, body.by_pc
    stage, pending, cleanup = sorted(body.data['finalizers'], key=lambda c: c['HandlerOffset'])
    if body.roots != {0, inner['FilterOffset'], inner['HandlerOffset'], outer['FilterOffset'], outer['HandlerOffset'],
                      stage['HandlerOffset'], pending['HandlerOffset'], cleanup['HandlerOffset']}:
        raise ValueError('unexpected ProcessRequest handler entry')

    # The stage and head registration unwind before the outer catch. The
    # reservation spans that catch, including the awaited error write.
    def region(c, start, end):
        return (c['TryOffset'] == start and start + c['TryLength'] == c['HandlerOffset']
                and c['HandlerOffset'] + c['HandlerLength'] == end)

    first = at[outer['TryOffset']]
    # The assembly passed to Native AOT has no PDB. Bind locals at their
    # typed definitions, then require the same slots in the handlers.
    reservation = _typed(rows[2], 'ServerApplication+Reservation')
    fields = _typed(rows[4], 'Wire+HeaderScratch')
    registration = _typed(rows[first + 1], 'System.Threading.CancellationTokenRegistration')
    buffer = _typed(rows[at[inner['TryOffset']] - 1], 'BodyBuffer')
    body.match(0, f"""ldc 0
        stloc {committed}
        ldloca {reservation}
        initobj ServerApplication+Reservation
        ldloca {fields}
        initobj Wire+HeaderScratch""")
    initial, version, response = body.writes(committed)
    if not initial == 1 < version < at[inner['TryOffset']] < at[inner['HandlerOffset']] < response < at[outer['FilterOffset']]:
        raise ValueError('unexpected ProcessRequest commit points')
    for index in (version, response):
        body.match(index - 1, f'ldc 1\nstloc {committed}')
    body.match(first, f"""ldarg System.Threading.CancellationTokenRegistration wake
        stloc {registration}""")
    body.match(at[inner['TryOffset']] - 1, f'stloc {buffer}')
    if (body.data['catches'] or not region(stage, inner['TryOffset'], pending['HandlerOffset'])
            or not region(pending, rows[first + 2]['start'], outer['FilterOffset'])
            or not region(cleanup, rows[first - 2]['start'], rows[-4]['start'])):
        raise ValueError('unexpected ProcessRequest finalizers')
    dispose = body.match(at[stage['HandlerOffset']], f"""ldloc {buffer}
        brfalse.s
        ldloc {buffer}
        callvirt System.IDisposable::Void Dispose()
        endfinally""")
    head = body.match(at[pending['HandlerOffset']], f"""ldloca {registration}
        constrained. System.Threading.CancellationTokenRegistration
        callvirt System.IDisposable::Void Dispose()
        endfinally""")
    release = body.match(at[cleanup['HandlerOffset']], f"""ldloca {fields}
        call Wire+HeaderScratch::Void Clear()
        ldloca {reservation}
        ldarg this
        ldfld Wire::System.Threading.Tasks.Task PendingApplication
        call ServerApplication+Reservation::Void Release(System.Threading.Tasks.Task)
        ldarg this
        ldnull
        stfld Wire::System.Threading.Tasks.Task PendingApplication
        endfinally""")
    if (dispose[1]['targets'] != [dispose[-1]['start']] or dispose[-1]['end'] != pending['HandlerOffset']
            or head[-1]['end'] != outer['FilterOffset'] or release[-1]['end'] != rows[-4]['start']):
        raise ValueError('unexpected ProcessRequest cleanup')
    return cleanup['HandlerOffset']


def _split_returns(body, writer, skip, cleanup):
    """Check the nullable result handed back to Session."""
    rows = body.rows
    # No normal fallthrough reaches the selector. Its unused alternative
    # throws. Both caught exits must store default(uint?) and leave through
    # cleanup to the same load/ret as the four other null exits and one debit.
    body.match(len(rows) - 4, 'ldnull\nthrow')
    nullable = 'System.Nullable`1[System.UInt32]'
    result = _typed(rows[-2], nullable)
    if (skip['targets'] != [rows[-4]['start']]
            or [i for i, r in enumerate(rows) if r['name'] == 'ret'] != [len(rows) - 1]):
        raise ValueError('unexpected ProcessRequest return')
    body.match(len(rows) - 2, f'ldloc {result}\nret')
    exits = [i for i, r in enumerate(rows) if rows[-2]['start'] in r['targets']]
    if len(exits) != 6 or exits[-1] != writer + 6 or rows[exits[-1]]['end'] != cleanup:
        raise ValueError('unexpected ProcessRequest exits')
    for i in exits:
        if i == exits[-2]:
            body.match(i - 3, f"""ldarg System.UInt32 used
                newobj {nullable}::Void .ctor(UInt32)
                stloc {result}
                leave""")
            continue
        temp = _typed(rows[i - 4], nullable)
        body.match(i - 4, f"""ldloca {temp}
            initobj {body.data['locals'][body.slot(temp)]}
            ldloc {temp}
            stloc {result}
            {'leave.s' if i == exits[-1] else 'leave'}""")


if __name__ == "__main__":
    extract(Path(sys.argv[1]), Path(sys.argv[2]))
