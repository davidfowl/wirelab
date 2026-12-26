"""Resolve the Release Session filters, WriteError call and both await paths."""
import json
from pathlib import Path
import sys
import re
import subprocess

if __package__:
    from .dispatch_path import INSPECT
else:
    from dispatch_path import INSPECT

WRITE = 'Wire::System.Threading.Tasks.ValueTask WriteError(Int32)'
TASK = 'System.Threading.Tasks.ValueTask'
AWAITER = 'System.Runtime.CompilerServices.ValueTaskAwaiter'
BUILDER = 'System.Runtime.CompilerServices.AsyncTaskMethodBuilder'


def check_await(method, rows, raw, begin, end, try_start, selector):
    """Recognize both completion paths in the Release Session state machine.

    We trust the inspector, the awaiter and builder contracts, including which
    state machine runs next, and the CLR's exception and finally semantics.
    """
    def check(ok):
        if not ok:
            raise ValueError('unexpected WriteError await')

    # Check a consecutive sequence. An integer operand denotes a one-byte
    # local or constant. A list denotes the resolved branch destinations.
    def block(pc, *instructions):
        for spec in instructions:
            op, operand = (spec, None) if isinstance(spec, str) else spec
            row = rows.get(pc)
            check(row and row['name'] == op)
            if isinstance(operand, int):
                check(row['end'] == pc + 2 and raw[pc + 1] == operand)
            elif isinstance(operand, list):
                check(row['targets'] == operand)
            else:
                check(row['symbol'] == operand)
            pc = row['end']
        return pc

    # Capture the state and awaiter fields by identity, including the
    # compiler-generated type number. A pending write must save the same
    # awaiter whose completion flag was sampled.
    state = rows[1]['symbol']
    owner, _, _ = state.partition('::')
    check(re.fullmatch(r'Wire\+<Session>d__\d+', owner))
    check(state == owner + '::Int32 <>1__state')
    machine = owner.split('+')[1]
    # #269. Removing four fixture awaits puts the final write at state 8.
    # ldc.i4.8 and ldc.i4.7 have no operand. Check those exact opcodes at
    # the store and both dispatches, including the shorter jump distances.
    saved = rows[begin + 32]['symbol']
    check(re.fullmatch(re.escape(owner + '::' + AWAITER) + r' <>u__\d+', saved or ''))
    register = (f'{BUILDER}::Void AwaitUnsafeOnCompleted[ValueTaskAwaiter,{machine}]'
                f'({AWAITER} ByRef, {machine} ByRef)')
    task, awaiter = raw[begin + 1], raw[begin + 10]
    check(method['locals'][task] == TASK and method['locals'][awaiter] == AWAITER)

    # For the final state number the entry dispatcher skips the normal
    # request loop, then jumps directly to the reload of the saved awaiter.
    resume = begin + 56
    done = begin + 85
    check(method['locals'][:2] == ['System.Int32', 'Wire'])
    # The commitment initializer before this dispatch can vary in length.
    # Anchor both branch targets to the same outer try. The earlier states
    # skip the selector reset and enter the try through its preceding nop.
    dispatch = try_start - 20
    block(0, 'ldarg.0', ('ldfld', state), 'stloc.0', 'ldarg.0',
          ('ldfld', owner + '::Wire <>4__this'), 'stloc.1', 'ldloc.0',
          'ldc.i4.8', ('ble.un.s', [dispatch]))
    check(block(dispatch, 'nop', 'ldloc.0', 'ldc.i4.7', ('ble.un.s', [try_start - 1]),
          'ldloc.0', 'ldc.i4.8', ('beq', [resume]),
          'ldarg.0', 'ldc.i4.0', ('stfld', selector), 'nop') == try_start)

    pc = block(begin, ('stloc.s', task), ('ldloca.s', task), ('call', f'{TASK}::{AWAITER} GetAwaiter()'),
               ('stloc.s', awaiter), ('ldloca.s', awaiter), ('call', f'{AWAITER}::Boolean get_IsCompleted()'),
               ('brtrue.s', [done]), 'ldarg.0', 'ldc.i4.8', 'dup', 'stloc.0', ('stfld', state),
               'ldarg.0', ('ldloc.s', awaiter), ('stfld', saved),
               'ldarg.0', ('ldflda', f'{owner}::{BUILDER} <>t__builder'),
               ('ldloca.s', awaiter), 'ldarg.0', ('call', register), ('leave', [len(raw) - 1]))
    check(pc == resume and rows[len(raw) - 1]['name'] == 'ret')
    pc = block(resume, 'ldarg.0', ('ldfld', saved), ('stloc.s', awaiter),
               'ldarg.0', ('ldflda', saved), ('initobj', AWAITER),
               'ldarg.0', 'ldc.i4.m1', 'dup', 'stloc.0', ('stfld', state))
    check(pc == done)
    check(block(done, ('ldloca.s', awaiter), ('call', f'{AWAITER}::Void GetResult()')) == end)

    # No alternate branch may bypass the call or enter midway through the await.
    incoming = [(pc, t) for pc, row in rows.items() for t in row['targets'] if begin <= t < end]
    check(incoming == [(dispatch + 7, resume), (begin + 18, done)])
    check(not any(begin <= r < end for r in method['roots']))


def extract(dll: Path, output: Path):
    method = json.loads(subprocess.check_output(['dotnet', INSPECT, dll], timeout=60))
    rows = {r['start']: r for r in method['rows']}
    raw = bytes.fromhex(method['bytes'])

    def find(symbol):
        [pc] = [p for p, r in rows.items() if r['symbol'] == symbol]
        return pc

    def token(pc, symbol):
        if rows[pc]['symbol'] != symbol or rows[pc]['end'] != pc + 5:
            raise ValueError((pc, symbol))
        return list(raw[pc + 1:pc + 5])

    def field(desc):
        [value] = {raw[p + 1:r['end']] for p, r in rows.items()
                   if re.fullmatch(r'Wire\+<Session>d__\d+::' + desc, r['symbol'] or '')}
        if len(value) != 4:
            raise ValueError(desc)
        return list(value)

    inner, outer = sorted(method['filters'], key=lambda c: c['FilterOffset'])
    i, j = inner['FilterOffset'], inner['HandlerOffset']
    k, handler = outer['FilterOffset'], outer['HandlerOffset']
    end = j + inner['HandlerLength']
    pump = find('Wire::System.Threading.Tasks.Task`1[Http11.HttpField[]] Pump(Mode, Int32, BodyBuffer, System.IO.Stream)')
    result = find('System.Runtime.CompilerServices.TaskAwaiter`1[Http11.HttpField[]]::Http11.HttpField[] GetResult()')

    # Without await the compiler emits pop and shortens both skip branches.
    # Diagnose this separately before interpreting their operands.
    calls = [pc for pc, row in rows.items() if row['symbol'] == WRITE]
    if len(calls) != 1:
        raise ValueError('expected one WriteError call')
    writer, = calls
    if rows[writer + 5]['name'] != 'stloc.s':
        raise ValueError('unexpected WriteError await')
    [exit_pc] = rows[handler + 32]['targets']
    [clear_pc] = rows[handler + 21]['targets']
    if not (outer['TryOffset'] < inner['TryOffset'] <= pump < result < i < j < end <= k < handler
            and i == inner['TryOffset'] + inner['TryLength'] and k == outer['TryOffset'] + outer['TryLength']
            and handler == k + 64 and outer['HandlerLength'] == 10 and writer == handler + 69
            and writer + 5 < exit_pc < handler + 256
            and rows[exit_pc]['name'] in ('leave.s', 'leave') and rows[exit_pc]['end'] == clear_pc
            and rows[clear_pc]['name'] == 'ldarg.0' and rows[clear_pc + 1]['name'] == 'ldnull'
            and rows[clear_pc + 2]['name'] == 'stfld' and rows[clear_pc + 2]['symbol'] == rows[k + 24]['symbol']):
        raise ValueError('unexpected exception regions')

    # The one external edge joins the selector test on normal exit from
    # the try. Lean checks the internal branches through the WriteError call.
    external = [(pc, dest) for pc, row in rows.items() if not k <= pc <= writer
                for dest in row['targets'] if k <= dest <= writer]
    if (external != [(k - 2, handler + 10)] or rows[k - 2]['name'] != 'leave.s'
            or {p for p in method['roots'] if k <= p <= writer} != {k, handler}):
        raise ValueError('unexpected entry into error selection')
    check_await(method, rows, raw, writer + 5, exit_pc,
                outer['TryOffset'], rows[handler + 3]['symbol'])

    # Bind typed stores. Lean checks the opcodes and corresponding reloads.
    def store(pc, expected):
        if rows[pc]['name'] != 'stloc.s' or rows[pc]['end'] != pc + 2:
            raise ValueError('unexpected store for ' + expected)
        slot = raw[pc + 1]
        if method['locals'][slot] != expected:
            raise ValueError('wrong local type for ' + expected)
        return slot

    selector = rows[handler + 3]
    if (selector['name'] != 'stfld'
            or not re.fullmatch(r'Wire\+<Session>d__\d+::Int32 <>7__wrap\d+', selector['symbol'])):
        raise ValueError('unexpected selector field')
    values = dict(
        eofLocal=store(i + 12, 'System.IO.EndOfStreamException'),
        exceptionLocal=store(k + 12, 'System.Exception'),
        selectorLocal=store(k + 80, 'System.Int32'),
        rejectionLocal=store(k + 113, 'Wire+Rejection'),
        skipWrite=exit_pc - (handler + 37), skipHandler=clear_pc - (handler + 26),
        inner=list(raw[i:end]), outer=list(raw[k:writer + 5]),
        eof=token(i, 'System.IO.EndOfStreamException'),
        committed=field(r'Boolean <committed>5__\d+'),
        text=token(j + 1, 'Incomplete request body'),
        ctor=token(j + 8, 'System.IO.InvalidDataException::Void .ctor(System.String, System.Exception)'),
        exception=token(k, 'System.Exception'), ex=field(r'System.Exception <ex>5__\d+'),
        invalid=token(k + 35, 'System.IO.InvalidDataException'), reject=token(k + 48, 'Wire+Rejection'),
        flag=token(handler + 3, selector['symbol']),
        status=token(handler + 64, 'Wire+Rejection::Int32 get_Status()'),
        write=token(writer, WRITE))
    with output.open('w') as f:
        print('namespace EOFBytes', file=f)
        for name, value in values.items():
            ty = 'Nat' if isinstance(value, int) else 'List Nat'
            print(f'def {name} : {ty} := {value}', file=f)
        print('end EOFBytes', file=f)


if __name__ == "__main__":
    extract(Path(sys.argv[1]), Path(sys.argv[2]))
