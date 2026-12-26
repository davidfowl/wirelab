"""Extract the three Session call sites and RequestLine EOF translation."""
import json,re,subprocess
from pathlib import Path

MEMORY = 'System.ReadOnlyMemory`1[System.Byte]'
SPAN = 'System.ReadOnlySpan`1[System.Byte]'
READ = f'Wire::System.Threading.Tasks.ValueTask`1[{MEMORY}] RequestLine(Boolean)'
AWAITER = f'System.Runtime.CompilerServices.ValueTaskAwaiter`1[{MEMORY}]'


def callers(session):
    """Bind the literals to the first line, optional replacement and field loop."""
    raw = bytes.fromhex(session['bytes'])
    rows = {r['start']: r for r in session['rows']}
    outer = max(session['filters'], key=lambda r: r['TryLength'])
    incoming = {}
    for pc, row in rows.items():
        for target in row['targets']:
            incoming.setdefault(target, []).append(pc)
    entries = set(session['roots']).union(incoming)

    def sites(symbol):
        return [pc for pc, row in rows.items() if row['symbol'] == symbol]

    first, retry, field = sites(READ)
    initial, replacement, header = sites(f'{AWAITER}::{MEMORY} GetResult()')
    parse, = sites(f'Wire::System.ValueTuple`3[System.String,System.String,System.Int32] ParseRequestLine({SPAN})')
    decode, = sites(f'Wire::System.ValueTuple`2[System.String,System.String] Field(Http11.HeaderProjection, Boolean ByRef, {SPAN})')
    if not (outer['TryOffset'] <= first - 2 < initial < retry < replacement
            < parse < field < header < decode < outer['FilterOffset']):
        raise ValueError('unexpected request head call order')

    def address(pc, slot):
        return rows[pc]['name'] == 'ldloca.s' and raw[pc + 1] == slot

    def stored_address(pc):
        return rows[pc]['name'] == 'stloc.s' and address(pc + 2, raw[pc + 1])

    def only_branch(target, source):
        return target not in session['roots'] and incoming.get(target) == [source]

    # Check the immediate, synchronously completed path to each GetResult.
    # The state machine's suspension and resumption remain trusted.
    for call, result in ((first, initial), (retry, replacement), (field, header)):
        if (rows[call - 2]['name'] != 'ldloc.1' or rows[call - 1]['name'] not in ('ldc.i4.0', 'ldc.i4.1')
                or rows[call]['name'] != 'call'
                or entries.intersection(range(call - 1, call + 25))
                or not stored_address(call + 5)
                or rows[call + 9]['symbol'] != f'System.Threading.Tasks.ValueTask`1[{MEMORY}]::{AWAITER} GetAwaiter()'
                or not stored_address(call + 14)
                or rows[call + 18]['symbol'] != f'{AWAITER}::Boolean get_IsCompleted()'
                or rows[call + 23]['name'] != 'brtrue.s' or rows[call + 23]['targets'] != [result - 2]
                or not only_branch(result - 2, call + 23) or not address(result - 2, raw[call + 15])):
            raise ValueError('unexpected request head caller')

    # stloc.3 after both reads. Only a nonempty first line skips the retry.
    # The join takes the address of that same local before ParseRequestLine.
    jump = initial + 13
    join = replacement + 6
    if (rows[initial + 5]['name'] != 'stloc.3' or not address(initial + 6, 3)
            or rows[initial + 8]['symbol'] != f'{MEMORY}::Boolean get_IsEmpty()'
            or rows[jump]['name'] != 'brfalse.s' or rows[jump]['targets'] != [join]
            or rows[jump]['end'] != retry - 2
            or rows[replacement + 5]['name'] != 'stloc.3' or not address(join, 3)
            or rows[join + 2]['symbol'] != f'{MEMORY}::{SPAN} get_Span()' or join + 7 != parse
            or entries.intersection(range(initial, retry))
            or entries.intersection(range(replacement, parse + 1)) != {join}
            or not only_branch(join, jump)):
        raise ValueError('unexpected empty-line branch')

    # Follow ordinary forward edges from the successful parser call to the
    # field read. Bind its result to the local projected into Field.
    reachable = {rows[parse]['end']}
    for pc, row in rows.items():
        if pc in reachable and pc < field:
            reachable.update(row['targets'])
            if row['flow'] in ('Next', 'Call', 'Cond_Branch'):
                reachable.add(row['end'])
    loop = incoming.get(field - 2, [])
    if (field - 2 not in reachable or rows[header + 5]['name'] != 'stloc.s'
            or not address(decode - 7, raw[header + 6])
            or rows[decode - 5]['symbol'] != f'{MEMORY}::{SPAN} get_Span()'
            or entries.intersection(range(decode - 5, decode + 1))
            or field - 2 in session['roots'] or len(loop) != 1 or loop[0] <= decode):
        raise ValueError('unexpected field loop')
    return [raw[pc - 1] for pc in (first, retry, field)]


def admission(session):
    # Follow the successful quota branch to the reset at the start of
    # each exchange. Lean checks the bytes against the outer EOF field.
    rows = {r['start']: r for r in session['rows']}
    admit, = [r for r in rows.values() if r['symbol'] == 'Quota::Boolean Admit(UInt32)']
    branch = rows[admit['end']]
    if admit['name'] != 'call' or branch['name'] not in ('brtrue', 'brtrue.s'):
        raise ValueError('unexpected quota branch')
    entry, = branch['targets']
    slots = [r for r in rows.values() if r['name'] == 'stfld' and
             re.fullmatch(r'Wire\+<Session>d__\d+::Boolean <committed>5__\d+', r['symbol'] or '')]
    store = slots[0]
    if not entry < store['start'] < min(r['start'] for r in rows.values() if r['symbol'] == READ):
        raise ValueError('missing initial commitment store')
    return list(bytes.fromhex(session['bytes'])[entry:store['end']])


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
    def read(*args):
        return json.loads(subprocess.check_output(['dotnet',str(inspect),*args,str(dll)]))
    session=read()
    line=read('RequestLine')
    args=callers(session)
    start,retry,field=args
    code=bytes.fromhex(line['bytes'])
    bypc={r['start']:r for r in line['rows']}
    def token(pc,symbol):
        r=bypc[pc]
        if r['symbol']!=symbol or r['end']!=pc+5: raise ValueError((pc,symbol))
        return list(code[pc+1:pc+5])
    if not re.fullmatch(r'Wire\+<RequestLine>d__\d+::Boolean first',bypc[22]['symbol']):
        raise ValueError('wrong guard')
    if bypc[27]['targets']!=[124] or bypc[124]['name']!='nop': raise ValueError('wrong prefetch branch')
    token(30,'Wire::System.Threading.Tasks.ValueTask Fill()')
    token(119,'System.Runtime.CompilerServices.ValueTaskAwaiter::Void GetResult()')
    token(130,'Wire::System.Threading.Tasks.ValueTask`1[System.ReadOnlyMemory`1[System.Byte]] LineBytes()')
    token(222,'System.Runtime.CompilerServices.ValueTaskAwaiter`1[System.ReadOnlyMemory`1[System.Byte]]::System.ReadOnlyMemory`1[System.Byte] GetResult()')
    if line['catches']!=[
        dict(TryOffset=125,TryLength=105,HandlerOffset=230,HandlerLength=15,type='System.IO.EndOfStreamException'),
        dict(TryOffset=14,TryLength=300,HandlerOffset=314,HandlerLength=25,type='System.Exception')]:
        raise ValueError('EOF region changed')
    # The overlong-line filter shares the try region. Its type test must
    # exclude EndOfStreamException, regardless of the lineOverflow flag.
    if (line['filters'] != [dict(TryOffset=125, TryLength=105, FilterOffset=245,
                                HandlerOffset=280, HandlerLength=34)]
            or bypc[245]['name'] != 'isinst'
            or bypc[245]['symbol'] != 'System.IO.InvalidDataException'
            or code[250:257] != bytes.fromhex('25 2d 04 26 16 2b 15')
            or bypc[278]['name'] != 'endfilter'):
        raise ValueError('unexpected request line filter')
    values=dict(reset=admission(session),startArg=start,retryArg=retry,fieldArg=field,guard=list(code[21:29]),firstToken=list(code[23:27]),
        handler=list(code[230:245]),reason=token(232,'Incomplete request head'),
        constructor=token(239,'System.IO.InvalidDataException::Void .ctor(System.String, System.Exception)'))
    print('Session literals',args,'prefetch outside EOF region, line await inside')
    with Path(target).open('w') as f:
        print('namespace HeadBytes',file=f)
        for k,v in values.items():
            print('def',k,':','Nat' if isinstance(v,int) else 'List Nat',':=',v,file=f)
        print('end HeadBytes',file=f)
