"""Extract the three Session call sites and RequestLine EOF translation."""
import re,sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from verification.body import VALUE_TASK, Body, write

MEMORY = 'System.ReadOnlyMemory`1[System.Byte]'
SPAN = 'System.ReadOnlySpan`1[System.Byte]'
FILL = f'ldarg this\ncall Wire::{VALUE_TASK} Fill()\nawait {VALUE_TASK}\n'
WAIT_ROWS = 3
READ = f'Wire::System.Threading.Tasks.ValueTask`1[{MEMORY}] RequestLine(Boolean)'


def callers(session, *, refill=False, field_wait=False, line_slot=None):
    """Bind the literals to the first line, optional replacement and field loop.

    refill and field_wait say whether that read waits for input first."""
    rows = {r['start']: r for r in session.rows}
    outer = max(session.data['filters'], key=lambda r: r['TryLength'])
    incoming = {}
    for pc, row in rows.items():
        for target in row['targets']:
            incoming.setdefault(target, []).append(pc)
    entries = session.roots.union(incoming)
    parse = f'Wire::System.ValueTuple`3[System.String,System.String,System.Int32] ParseRequestLine({SPAN})'
    decode = f'Wire::System.ValueTuple`2[System.String,System.String] Field(Http11.HeaderProjection, Boolean ByRef, {SPAN})'
    first, retry, field = [i for i, r in enumerate(session.rows) if r['symbol'] == READ]
    end, use = session.only(parse), session.only(decode)
    if not (outer['TryOffset'] <= session.rows[first - 2]['start'] and first < retry < end < field < use
            and session.rows[use]['start'] < outer['FilterOffset']):
        raise ValueError('unexpected request head call order')

    # The first line and its one replacement share a local. Only a nonempty
    # first line skips the replacement, and ParseRequestLine reads that local.
    line = line_slot or f'{MEMORY} line'
    if not line.startswith(MEMORY + ' '):
        raise ValueError('unexpected line local')
    read = f'ldarg this\nldc\ncall {READ}\nawait {VALUE_TASK}`1[{MEMORY}]\n'
    # The wait after a blank line sits between the branch and the read.
    prefetch = FILL if refill else ''
    block = session.match(first - 2, f'''{read}stloc {line}
        ldloca {line}
        call {MEMORY}::Boolean get_IsEmpty()
        *
        {prefetch}{read}stloc {line}
        ldloca {line}
        call {MEMORY}::{SPAN} get_Span()
        call {parse}''')
    skip, join = block[7], block[-3]['start']
    if skip['name'] != 'brfalse.s' or skip['targets'] != [join] or incoming[join] != [skip['start']]:
        raise ValueError('unexpected empty-line branch')
    raw_line = session.rows[field + 2]['slot']
    session.match(field - 2, f'{read}stloc {raw_line}')
    session.match(use - 2, f'ldloca {raw_line}\ncall {MEMORY}::{SPAN} get_Span()\ncall {decode}')

    # Follow ordinary forward edges from the successful parser call to the
    # field read. Bind its result to the local projected into Field.
    start = session.rows[field - 2 - (WAIT_ROWS if field_wait else 0)]['start']
    reachable = {session.rows[end]['end']}
    for pc, row in rows.items():
        if pc in reachable and pc < start:
            reachable.update(row['targets'])
            if row['flow'] in ('Next', 'Call', 'Cond_Branch'):
                reachable.add(row['end'])
    loop = incoming.get(start, [])
    if start not in reachable or start in session.roots or len(loop) != 1 or loop[0] <= session.rows[use]['start']:
        raise ValueError('unexpected field loop')
    # Lean decodes the constant from its opcode.
    return [session.raw[session.rows[i - 1]['start']] for i in (first, retry, field)]


def waits(session):
    """Say which of the three reads waits for its first byte before it starts.

    Every Fill in Session must belong to one of them. HeadEOF.lean decides
    from these flags what EOF at each read means."""
    found = []
    for i, row in enumerate(session.rows):
        if row['symbol'] == READ:
            try:
                session.match(i - 2 - WAIT_ROWS, FILL)
                found.append(True)
            except ValueError:
                found.append(False)
    fills = sum(row['symbol'] == f'Wire::{VALUE_TASK} Fill()' for row in session.rows)
    if len(found) != 3 or fills != sum(found):
        raise ValueError('unexpected wait for input')
    return found


def admission(session):
    # Follow the successful quota branch to the reset at the start of
    # each exchange. Lean checks the bytes against the outer EOF local.
    admit = session.only('Quota::Boolean Admit(UInt32)', 'call')
    branch = session.rows[admit + 1]
    if branch['name'] not in ('brtrue', 'brtrue.s'):
        raise ValueError('unexpected quota branch')
    entry, = branch['targets']
    store = session.rows[session.writes('System.Boolean committed')[0]]
    if not entry < store['start'] < min(r['start'] for r in session.rows if r['symbol'] == READ):
        raise ValueError('missing initial commitment store')
    return list(session.raw[entry:store['end']])


def projection_names(source):
    """Keep every request protocol switch arm independent of app selection.

    This source guard complements the compiled call checks. Fail closed if
    either spelling changes so a new arm cannot silently become optional.
    """
    classifier = source.split('static string? ProtocolName(', 1)[1].split('};', 1)[0]
    entries = re.findall(r'(\d+) when Ascii\.EqualsIgnoreCase\(name, "([^"]+)"u8\) => "([^"]+)"', classifier)
    switch = source.split('switch (name)', 1)[1].split('var headers = capture', 1)[0]
    arms = re.findall(r'case "([^"]+)":', switch)
    if (not entries or classifier.count('=>') != len(entries) + 2
            or switch.count('case ') != len(arms)
            or sorted(arms) != sorted(name for _, name, _ in entries)
            or any(int(width) != len(name) or name != key for width, name, key in entries)):
        raise ValueError('Header projection and protocol dispatch disagree')


def extract(inspect,dll,target):
    projection_names((Path(__file__).resolve().parents[1] / 'src/csharp/Server.cs').read_text())
    session=Body(dll,inspect=inspect)
    line=Body(dll,'RequestLine',inspect=inspect)
    fills=waits(session)
    args=callers(session,refill=fills[1],field_wait=fills[2])
    # RequestLine starts with the line itself. A wait inside it would turn
    # EOF between requests into an incomplete line.
    block=line.match(0,f'''
        ldarg this
        call Wire::System.Threading.Tasks.ValueTask`1[{MEMORY}] LineBytes()
        await {VALUE_TASK}`1[{MEMORY}]
        stloc
        leave.s''')
    values=dict(reset=admission(session),startArg=args[0],retryArg=args[1],fieldArg=args[2],
        startWaits=fills[0],retryWaits=fills[1],fieldWaits=fills[2],
        **translation(line,block))
    print('Session literals',args,'waits',fills,'line await inside the EOF region')
    write(target,'HeadBytes',values)


def translation(line, block, *, exception_slot=None):
    # Only LineBytes and its await belong inside this catch.
    begin=block[-5]['start']
    region=dict(TryOffset=begin,TryLength=block[-1]['end']-begin)
    ex = exception_slot or 'System.IO.EndOfStreamException ex'
    if not ex.startswith('System.IO.EndOfStreamException '):
        raise ValueError('unexpected EOF exception local')
    ctor='System.IO.InvalidDataException::Void .ctor(System.String, System.Exception)'
    i=line.by_pc[block[-1]['end']]
    wrap=line.match(i,f'''
        stloc {ex}
        ldstr Incomplete request head
        ldloc {ex}
        newobj {ctor}
        throw''')
    lo,hi=wrap[0]['start'],wrap[-1]['end']
    if line.data['catches']!=[dict(**region,HandlerOffset=lo,HandlerLength=hi-lo,type='System.IO.EndOfStreamException')]:
        raise ValueError('EOF region changed')
    # The overlong-line filter shares the try region. Its type test must
    # exclude EndOfStreamException, regardless of the lineOverflow flag.
    test=line.match(i+5,'''
        isinst System.IO.InvalidDataException
        dup
        brtrue.s
        pop
        ldc 0
        br.s''')
    [skip],[done]=test[2]['targets'],test[5]['targets']
    [only]=line.data['filters']
    if (skip!=test[-1]['end'] or line.rows[line.by_pc[done]]['name']!='endfilter'
            or {k:only[k] for k in ('TryOffset','TryLength','FilterOffset')}!=dict(**region,FilterOffset=hi)
            or only['HandlerOffset']!=line.rows[line.by_pc[done]]['end']):
        raise ValueError('unexpected request line filter')
    return dict(eofSlot=line.slot(ex), handler=line.code(lo,hi),
                reason=line.token(i+1,'Incomplete request head'),constructor=line.token(i+3,ctor))
